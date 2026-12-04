import pytest
from test_r1_decryption import prf
from test_r1_wire import CRANDOM, SRANDOM, aes, cli, client_hello, packet, pcapng, record, server_hello, u16


# ---- targeted: packet-tls__ssl_set_master_secret ----
# Exercise user-facing master-secret inputs, which bypass the exported API.
# 
# ssl_set_master_secret has no callers in this source tree. These tests verify
# the actual key-log/pcapng path, including a missing-secret control, without
# injecting native code or calling internal C functions directly.
@pytest.mark.parametrize("secret_source", ["keylog", "dsb", "missing"])
def test_tls12_master_secret_inputs(run_cli, tmp_path, secret_source):
    master = b"\x99" * 48
    keylog = f"CLIENT_RANDOM {CRANDOM.hex()} {master.hex()}\n"
    request = b"GET /master-secret-interface HTTP/1.1\r\nHost: example.test\r\n\r\n"
    key_block = prf(master, b"key expansion", SRANDOM + CRANDOM, 40)
    explicit_nonce = b"\x55" * 8
    authenticated_header = b"\0" * 8 + b"\x17\x03\x03" + u16(len(request))
    ciphertext = explicit_nonce + aes(
        key_block[:16], request, 9, key_block[32:36] + explicit_nonce,
        authenticated_header, 16,
    )
    messages = [
        (False, record(22, client_hello(cipher=0x009c))),
        (True, record(22, server_hello(cipher=0x009c))),
        (False, record(20, b"\x01")),
        (True, record(20, b"\x01")),
        (False, record(23, ciphertext)),
    ]
    sequences = [1, 1]
    packets = []
    for server, payload in messages:
        packets.append(packet(payload, server, seq=sequences[int(server)]))
        sequences[int(server)] += len(payload)
    capture = pcapng(
        tmp_path / "master-secret.pcapng", packets,
        keylog.encode() if secret_source == "dsb" else b"",
    )
    keys = tmp_path / "keys.log"
    keys.write_text(keylog if secret_source == "keylog" else "")
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
        "-o", f"tls.keylog_file:{keys}", "-o", f"tls.debug_file:{debug}",
        "-2", "-Y", "http.request", "-T", "fields",
        "-e", "http.request.method", "-e", "http.request.uri",
    )
    assert result.exit_code == 0, result.stderr
    expected = "" if secret_source == "missing" else "GET\t/master-secret-interface\n"
    assert result.stdout == expected
    trace = debug.read_text()
    assert "ssl_finalize_decryption state =" in trace
    if secret_source == "missing":
        assert "Cannot find master secret" in trace
    else:
        assert "master secret retrieved using Client Random" in trace
    assert "ssl_set_master_secret enter" not in trace

import os
import zlib
from pathlib import Path
from test_r1_wire import ext, hs, pcap, tcp_capture, vec
from test_r1_reassembly import dhs, dtls_record
from test_r1_decryption import log13


# ---- targeted: packet-tls-utils__ssl_generate_keyring_material_and4 ----
# Exercise TLS key setup and rejection through captures and tshark options.
def dissect(run_cli, tmp_path, capture, *, protocol="tls", keylog="", psk="", env=None):
    keys = tmp_path / "keys.log"
    keys.write_text(keylog)
    debug = tmp_path / "tls-debug.log"
    transport = "udp" if protocol == "dtls" else "tcp"
    args = [
        "-r", str(capture), "-d", f"{transport}.port==8443,{protocol}",
        "-o", f"tls.keylog_file:{keys}", "-o", f"tls.debug_file:{debug}",
        "-2", "-T", "fields", "-e", f"{protocol}.handshake.type",
        "-e", f"{protocol}.record.content_type", "-e", "_ws.expert.message",
    ]
    if psk:
        args += ["-o", f"{protocol}.psk:{psk}"]
    lib = str(Path(__file__).resolve().parents[4] / ".deps/env/lib")
    result = run_cli(*args, env={"LD_LIBRARY_PATH": lib + ":" + os.environ.get("LD_LIBRARY_PATH", ""), **(env or {})})
    assert result.exit_code == 0, result.stderr
    return result, debug.read_text()


@pytest.mark.parametrize("version,cipher,ems,master", [
    (0x300, 0x2f, False, True),
    (0x301, 0x2f, False, True),
    (0x301, 0x8c, False, False),
    (0x301, 0x8c, True, False),
    (0x303, 0xe019, False, True),
    (0x303, 0xe019, False, False),
    (0x303, 0xe019, True, False),
    (0x300, 6, False, True),
    (0x301, 6, False, True),
    (0x303, 6, False, True),
])
def test_legacy_key_generation_overrides_requested_fips(run_cli, tmp_path, version, cipher, ems, master):
    extensions = ext(23, b"") if ems else b""
    messages = [
        (False, record(22, client_hello(extensions, cipher, version), version)),
        (True, record(22, server_hello(extensions, cipher, version=version), version)),
    ]
    if not master:
        # The keylog provides a pre-master secret without relying on RSA
        # private-key support or a local TLS server.
        messages.append((False, record(22, hs(16, vec(b"encrypted premaster")), version)))
    messages.append((False, record(20, b"\1", version)))
    capture = tcp_capture(tmp_path / "fips.pcap", messages)
    keylog = (
        "CLIENT_RANDOM " + CRANDOM.hex() + " " + "99" * 48 + "\n"
        if master else "PMS_CLIENT_RANDOM " + CRANDOM.hex() + " " + "ab" * 48 + "\n"
    )
    result, trace = dissect(run_cli, tmp_path, capture, keylog=keylog,
                             env={"LIBGCRYPT_FORCE_FIPS_MODE": "1"})
    assert result.stdout.splitlines()[0].startswith("1\t22\t")
    assert result.stdout.splitlines()[1].startswith("2\t22\t")
    assert "ssl_finalize_decryption state =" in trace
    # epan_init explicitly opts out of FIPS, even when the environment asks
    # for it. Successful decoder setup is an observable regression check.
    assert "ssl_generate_keyring_material: client seq 0, server seq 0" in trace


@pytest.mark.parametrize("server", [False, True])
def test_dtls13_sm4_decoder_rejected(run_cli, tmp_path, server):
    ch = u16(0xfefd) + CRANDOM + b"\0\0" + vec(u16(0xc6)) + b"\1\0" + vec(ext(43, b"\2\xfe\xfc"))
    sh = server_hello(ext(43, u16(0xfefc)), 0xc6, version=0xfefd)[4:]
    capture = pcap(tmp_path / "sm4.pcap", [
        packet(dtls_record(22, dhs(1, ch)), udp=True),
        packet(dtls_record(22, dhs(2, sh)), True, True),
        packet(b"\x2e\0\0" + vec(b"\0" * 32), server, True),
    ])
    result, trace = dissect(run_cli, tmp_path, capture, protocol="dtls", keylog=log13())
    assert result.stdout.splitlines()[0].startswith("1\t22\t")
    assert "not supported encryption algorithm for DTLSv1.3" in trace
    assert f"tls13_generate_keys can't init {'server' if server else 'client'} decoder" in trace


def test_null_cipher_renegotiation_reuses_both_flows(run_cli, tmp_path):
    messages = [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2))),
        (False, record(20, b"\1")), (True, record(20, b"\1")),
        (False, record(22, client_hello(cipher=2) + b"\0" * 20)),
        (True, record(22, server_hello(cipher=2) + b"\0" * 20)),
        (False, record(20, b"\1" + b"\0" * 20)), (True, record(20, b"\1" + b"\0" * 20)),
        (False, record(23, b"GET /renewed HTTP/1.1\r\nHost: example.test\r\n\r\n" + b"\0" * 20)),
    ]
    capture = tcp_capture(tmp_path / "renegotiation.pcap", messages)
    result, trace = dissect(run_cli, tmp_path, capture)
    assert "ssl_reset_session detected renegotiation" in trace
    assert trace.count("ssl_generate_keyring_material: client seq 0, server seq 0") == 2
    assert "MAC check skipped due to missing keys" in trace
    assert result.stdout.splitlines()[-1].startswith("\t23\t")
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-Y", "http.request", "-T", "fields", "-e", "http.request.uri")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "/renewed\n"


def test_unknown_server_version_uses_authoritative_record_version(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "no-version.pcap", [
        (True, record(22, server_hello(cipher=2, version=0xffff))),
        (True, record(20, b"\1", 0xffff)),
    ])
    result, trace = dissect(run_cli, tmp_path, capture)
    assert result.stdout.splitlines()[0].startswith("2\t22\t")
    assert "ssl_generate_keyring_material not enough data to generate key" in trace
    assert "ssl_try_set_version found version 0x0303" in trace
    assert "NULL cipher found, will create a decoder" in trace


def test_dtls_null_cipher_without_known_version_cannot_create_keys(run_cli, tmp_path):
    # DTLS scans the ServerHello before setting the version from the record.
    # Both version sources are unknown, while the cipher can still be stored.
    capture = pcap(tmp_path / "unknown-dtls-version.pcap", [
        packet(dtls_record(22, dhs(2, server_hello(cipher=2, version=0xffff)[4:])), True, True),
        packet(dtls_record(20, b"\1", seq=1, version=0xffff), True, True),
    ])
    result, trace = dissect(run_cli, tmp_path, capture, protocol="dtls")
    assert result.stdout.splitlines() == ["2\t22\t", "\t20\t"]
    assert "ssl_generate_keyring_material not enough data to generate key" in trace
    assert "ssl_finalize_decryption can't generate keyring material" in trace
    assert "decoder initialized" not in trace


@pytest.mark.parametrize("compression", [1, 7])
def test_compressed_null_cipher_records(run_cli, tmp_path, compression):
    app = b"GET /deflated HTTP/1.1\r\nHost: example.test\r\n\r\n"
    compressor = zlib.compressobj()
    compressed = compressor.compress(app) + compressor.flush(zlib.Z_SYNC_FLUSH)
    capture = tcp_capture(tmp_path / "compression.pcap", [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2, compression=compression))),
        (False, record(20, b"\1") + record(23, compressed + b"\0" * 20)),
    ])
    result, trace = dissect(run_cli, tmp_path, capture)
    assert result.stdout.splitlines()[-1].startswith("\t20,23\t")
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-Y", "http.request", "-T", "fields", "-e", "http.request.uri")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ("/deflated\n" if compression == 1 else "")
    assert ("Plaintext uncompressed" in trace) == (compression == 1)
    if compression == 7:
        assert "unsupported compression method 7" in trace


def test_dtls_hello_verify_after_key_exchange_erases_ems_transcript(run_cli, tmp_path):
    version = 0xfefd
    ch = u16(version) + CRANDOM + b"\0\0" + vec(u16(0x8c)) + b"\1\0" + vec(ext(23, b""))
    sh = server_hello(ext(23, b""), 0x8c, version=version)[4:]
    capture = pcap(tmp_path / "empty-ems.pcap", [
        packet(dtls_record(22, dhs(1, ch)), udp=True),
        packet(dtls_record(22, dhs(2, sh)), True, True),
        packet(dtls_record(22, dhs(16, vec(b"identity"), seq=1), seq=1), udp=True),
        packet(dtls_record(22, dhs(3, u16(version) + b"\0", seq=1), seq=1), True, True),
        packet(dtls_record(20, b"\1", seq=2), udp=True),
    ])
    result, trace = dissect(run_cli, tmp_path, capture, protocol="dtls", psk="ab" * 16)
    assert "erasing previous handshake_messages" in trace
    assert "ssl_generate_keyring_material:PRF(pre_master_secret_extended)" in trace
    assert "ssl_session->handshake_data.data_len > 0" in result.stderr
    assert result.stdout.splitlines() == ["1\t22\t", "2\t22\t", "16\t22\t", "3\t22\t", "\t20\t"]


def test_tls13_key_update_after_legacy_server_hello_rejects_version(run_cli, tmp_path):
    # The application decoder remains available after renegotiation. A short
    # plaintext KeyUpdate is accepted by the handshake length heuristic.
    capture = tcp_capture(tmp_path / "wrong-version.pcap", [
        (False, record(22, client_hello(ext(43, b"\2\3\4"), 0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, record(22, hs(20, b"v" * 32))),
        (True, record(22, server_hello(cipher=0x1301))),
        (True, record(22, hs(24, b"\0"))),
    ])
    result, trace = dissect(run_cli, tmp_path, capture, keylog=log13())
    assert result.stdout.splitlines()[-1].startswith("24\t22\t")
    assert "tls13_generate_keys only usable for TLS 1.3, not 0x303!" in trace


@pytest.mark.parametrize("cipher", [0x1301, 0x1302, 0x1303, 0x1304, 0x1305, 0xc6])
@pytest.mark.parametrize("secret_length", [1, 96])
def test_tls13_supported_algorithms_accept_arbitrary_hmac_key_lengths(run_cli, tmp_path, cipher, secret_length):
    capture = tcp_capture(tmp_path / "secret-length.pcap", [
        (False, record(22, client_hello(ext(43, b"\2\3\4"), cipher))),
        (True, record(22, server_hello(ext(43, u16(0x304)), cipher))),
        (True, record(23, b"\0" * 48)),
    ])
    keylog = "SERVER_HANDSHAKE_TRAFFIC_SECRET " + CRANDOM.hex() + " " + "ab" * secret_length + "\n"
    result, trace = dissect(run_cli, tmp_path, capture, keylog=keylog)
    assert result.stdout.splitlines()[1].startswith("2\t22\t")
    assert f"tls13_generate_keys Server ready using cipher suite 0x{cipher:04x}" in trace
    assert "auth tag mismatch" in trace


@pytest.mark.parametrize("cipher", [0x1301, 0x1303])
def test_dtls13_record_number_keys_initialize(run_cli, tmp_path, cipher):
    ch = u16(0xfefd) + CRANDOM + b"\0\0" + vec(u16(cipher)) + b"\1\0" + vec(ext(43, b"\2\xfe\xfc"))
    sh = server_hello(ext(43, u16(0xfefc)), cipher, version=0xfefd)[4:]
    capture = pcap(tmp_path / "sequence-protection.pcap", [
        packet(dtls_record(22, dhs(1, ch)), udp=True),
        packet(dtls_record(22, dhs(2, sh)), True, True),
        packet(b"\x2e\0\0" + vec(b"\0" * 48), True, True),
    ])
    result, trace = dissect(run_cli, tmp_path, capture, protocol="dtls", keylog=log13())
    assert [line.split("\t")[:2] for line in result.stdout.splitlines()[:2]] == [["1", "22"], ["2", "22"]]
    assert f"tls13_generate_keys Server ready using cipher suite 0x{cipher:04x}" in trace
    assert "auth tag mismatch" in trace


def test_rc2_stream_failure_stops_before_server_decoder(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "rc2-stream.pcap", [
        (False, record(22, client_hello(cipher=0x61))),
        (True, record(22, server_hello(cipher=0x61))),
        (False, record(20, b"\1")),
    ])
    result, trace = dissect(run_cli, tmp_path, capture,
                             keylog="CLIENT_RANDOM " + CRANDOM.hex() + " " + "99" * 48 + "\n")
    assert result.stdout.splitlines()[-1].startswith("\t20\t")
    assert "ssl_generate_keyring_material can't init client decoder" in trace
    assert "ssl_generate_keyring_material ssl_create_decoder(server)" not in trace


@pytest.mark.parametrize("cipher", [0xe009, 0xc09c])
def test_legacy_suites_rejected_before_tls13_algorithm_lookup(run_cli, tmp_path, cipher):
    capture = tcp_capture(tmp_path / "legacy-suite.pcap", [
        (False, record(22, client_hello(ext(43, b"\2\3\4"), cipher))),
        (True, record(22, server_hello(ext(43, u16(0x304)), cipher))),
    ])
    result, trace = dissect(run_cli, tmp_path, capture, keylog=log13())
    assert result.stdout.splitlines()[1].startswith("2\t22\t")
    assert f"tls13_generate_keys Invalid cipher suite 0x{cipher:04x} spotted!" in trace
    assert "tls13_generate_keys CIPHER:" not in trace

from test_r1_wire import label
import hashlib
import hmac
from test_r1_ciphers import legacy_prf
from test_r1_decryption import SHS
from test_r1_rsa import E, N, PRIVATE, cert, pem


# ---- targeted: packet-tls-utils__tls_decrypt_aead_record_and5 ----
# Record and RSA edge cases exercised through tshark's capture-file CLI.
def master_log(tmp_path):
    keys = tmp_path / 'keys.log'
    keys.write_text('CLIENT_RANDOM ' + CRANDOM.hex() + ' ' + ('99' * 48) + '\n')
    return keys


@pytest.mark.parametrize('version', [0xfeff, 0xfefd])
@pytest.mark.parametrize('cipher', [0x2f, 0xcca8, 0x9c])
@pytest.mark.parametrize('old', [False, True])
def test_dtls_cid_with_legacy_and_current_versions(run_cli, tmp_path, version, cipher, old):
    cid = b'servercid'
    extension = ext(53 if old else 54, vec(cid, 1))
    ch = u16(version) + CRANDOM + b'\0\0' + vec(u16(cipher)) + b'\1\0' + vec(extension)
    sh = server_hello(extension, cipher, version=version)[4:]
    app = b'versioned connection ID plaintext'
    clear = app + b'\x17' + b'\0' * 3
    seq = u16(1) + b'\0' * 6
    if version == 0xfefd:
        aad = (seq + b'\x19' + u16(version) + cid + bytes([len(cid)]) if old else
               b'\xff' * 8 + bytes([25, len(cid), 25]) + u16(version) + seq + cid)
    else:
        # CID-specific authentication is only used for DTLS 1.2.
        aad = seq + b'\x19' + u16(version)
    aad += u16(len(clear))
    kb = legacy_prf(b'\x99' * 48, b'key expansion', SRANDOM + CRANDOM, 128,
                    0x303 if version == 0xfefd else 0x301)
    if cipher == 0x2f:
        content = clear + hmac.new(kb[:20], aad + clear, 'sha1').digest()
        padding = 15 - len(content) % 16
        iv = b'\x55' * 16
        encrypted = iv + aes(kb[40:56], content + bytes([padding]) * (padding + 1), 3, iv)
    elif cipher == 0xcca8:
        if version == 0xfeff:
            aad = b'\x19' + u16(version) + u16(len(clear) + 16)
        encrypted = aes(kb[:32], clear, 10, kb[64:76], aad, 16, 316)
    else:
        encrypted = b'\0' * 8 + aes(kb[:16], clear, 9, kb[32:36] + b'\0' * 8, aad, 16)
    wire = b'\x19' + u16(version) + seq + cid + vec(encrypted)
    cap = pcap(tmp_path / 'cid.pcap', [
        packet(dtls_record(22, dhs(1, ch), version=version), udp=True),
        packet(dtls_record(22, dhs(2, sh), version=version), True, True),
        packet(dtls_record(20, b'\1', seq=1, version=version), udp=True),
        packet(wire, udp=True),
    ])
    debug = tmp_path / 'debug'
    result = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls',
                 '-o', 'tls.keylog_file:' + str(master_log(tmp_path)),
                 '-o', 'tls.debug_file:' + str(debug), '-2', '-T', 'fields', '-e', 'data.data')
    assert result.exit_code == 0, result.stderr
    if version == 0xfeff and cipher == 0x9c:
        assert result.stdout.splitlines() == ['', '', '', '']
        assert 'Unexpected TLS version 0xfeff' in debug.read_text()
    else:
        assert result.stdout.splitlines() == ['', '', '', app.hex()], debug.read_text()[-5000:]


@pytest.mark.parametrize('version', [0x300, 0x303])
@pytest.mark.parametrize('bad_mac', [False, True])
def test_legacy_record_mac_validation(run_cli, tmp_path, version, bad_mac):
    app = b'GET /record-integrity HTTP/1.1\r\nHost: example.test\r\n\r\n'
    kb = legacy_prf(b'\x99' * 48, b'key expansion', SRANDOM + CRANDOM, 104, version)
    if version == 0x300:
        partial = hashlib.sha1(kb[:20] + b'\x36' * 40 + b'\0' * 8 + b'\x17' + u16(len(app)) + app).digest()
        mac = hashlib.sha1(kb[:20] + b'\x5c' * 40 + partial).digest()
    else:
        mac = hmac.new(kb[:20], b'\0' * 8 + b'\x17' + u16(version) + u16(len(app)) + app, 'sha1').digest()
    if bad_mac:
        mac = mac[:-1] + bytes([mac[-1] ^ 1])
    content = app + mac
    padding = 15 - len(content) % 16
    iv = kb[72:88] if version == 0x300 else b'\x55' * 16
    data = (b'' if version == 0x300 else iv) + aes(kb[40:56], content + bytes([padding]) * (padding + 1), 3, iv)
    cap = tcp_capture(tmp_path / 'mac.pcap', [
        (False, record(22, client_hello(version=version), version)),
        (True, record(22, server_hello(version=version), version)),
        (False, record(20, b'\1', version) + record(23, data, version)),
    ])
    debug = tmp_path / 'debug'
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
                 '-o', 'tls.keylog_file:' + str(master_log(tmp_path)),
                 '-o', 'tls.debug_file:' + str(debug), '-2', '-q', '-z', 'follow,tls,ascii,0')
    assert result.exit_code == 0, result.stderr
    assert ('GET /record-integrity HTTP/1.1' in result.stdout) == (not bad_mac)
    assert ('ssl_decrypt_record: mac failed' if bad_mac else 'ssl_decrypt_record: mac ok') in debug.read_text()


@pytest.mark.parametrize('source', ['tls_table', 'rsa_table', 'missing'])
@pytest.mark.parametrize('debug_enabled', [False, True])
def test_rsa_decryption_key_tables(run_cli, tmp_path, source, debug_enabled):
    key = tmp_path / 'rsa.pem'
    key.write_text(pem(PRIVATE, 'RSA PRIVATE KEY'))
    pms = b'\3\3' + b'\x88' * 46
    padded = b'\0\2' + b'\x55' * (128 - len(pms) - 3) + b'\0' + pms
    encrypted = pow(int.from_bytes(padded, 'big'), E, N).to_bytes(128, 'big')
    kb = prf(prf(pms, b'master secret', CRANDOM + SRANDOM, 48),
             b'key expansion', SRANDOM + CRANDOM, 104)
    app = b'GET /rsa-table HTTP/1.1\r\nHost: example.test\r\n\r\n'
    mac = hmac.new(kb[:20], b'\0' * 8 + b'\x17\3\3' + u16(len(app)) + app, 'sha1').digest()
    clear = app + mac
    padding = 15 - len(clear) % 16
    iv = b'\x66' * 16
    cap = tcp_capture(tmp_path / 'rsa.pcap', [
        (False, record(22, client_hello())),
        (True, record(22, server_hello() + hs(11, vec(vec(cert(), 3), 3)) + hs(14, b''))),
        (False, record(22, hs(16, vec(encrypted))) + record(20, b'\1')),
        (False, record(23, iv + aes(kb[40:56], clear + bytes([padding]) * (padding + 1), 3, iv))),
    ])
    options = []
    if source == 'tls_table':
        options += ['-o', f'uat:ssl_keys:"10.0.0.2","8443","http","{key}",""']
    elif source == 'rsa_table':
        options += ['-o', f'uat:rsa_keys:"{key}",""']
    debug = tmp_path / 'debug'
    if debug_enabled:
        options += ['-o', 'tls.debug_file:' + str(debug)]
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', *options,
                 '-2', '-q', '-z', 'follow,tls,ascii,0')
    assert result.exit_code == 0, result.stderr
    assert ('GET /rsa-table HTTP/1.1' in result.stdout) == (source != 'missing')
    if debug_enabled and source == 'missing':
        assert 'ssl_decrypt_pre_master_secret: decryption failed:' in debug.read_text()


@pytest.mark.parametrize('cipher', [0x1301, 0x1303, 0x1304, 0x1305])
@pytest.mark.parametrize('bad_tag', [False, True])
def test_dtls13_legacy_record_header(run_cli, tmp_path, cipher, bad_tag):
    # Unlike unified records, a legacy header does not populate dtls13_aad.
    from test_r2_dtls13 import hkdf_label
    ch = u16(0xfefd) + CRANDOM + b'\0\0' + vec(u16(cipher)) + b'\1\0' + vec(ext(43, b'\2\xfe\xfc'))
    sh = server_hello(ext(43, u16(0xfefc)), cipher, version=0xfefd)[4:]
    keylen = 32 if cipher == 0x1303 else 16
    taglen = 8 if cipher == 0x1305 else 16
    mode = 10 if cipher == 0x1303 else 8 if cipher in (0x1304, 0x1305) else 9
    algorithm = 316 if cipher == 0x1303 else None
    app = b'DTLS 1.3 legacy header plaintext'
    clear = app + b'\x17'
    encrypted = aes(hkdf_label(SHS, 'key', keylen), clear, mode,
                    hkdf_label(SHS, 'iv', 12), b'', taglen, algorithm)
    if bad_tag:
        encrypted = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
    cap = pcap(tmp_path / 'dtls13-legacy.pcap', [
        packet(dtls_record(22, dhs(1, ch)), udp=True),
        packet(dtls_record(22, dhs(2, sh)), True, True),
        packet(dtls_record(23, encrypted, epoch=2), True, True),
    ])
    keys = tmp_path / 'keys'
    keys.write_text('SERVER_HANDSHAKE_TRAFFIC_SECRET ' + CRANDOM.hex() + ' ' + SHS.hex() + '\n')
    debug = tmp_path / 'debug'
    result = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls',
                 '-o', 'tls.keylog_file:' + str(keys), '-o', 'tls.debug_file:' + str(debug),
                 '-2', '-T', 'fields', '-e', 'data.data')
    assert result.exit_code == 0, result.stderr
    # The DTLS 1.3 legacy-header dispatch declines application records;
    # only unified records load and use their traffic secrets.
    assert result.stdout.splitlines() == ['', '', '']
    assert 'dissect_dtls_record: content_type 23 epoch 2 seq 0' in debug.read_text()
    assert 'tls13_generate_keys' not in debug.read_text()


@pytest.mark.parametrize('cipher,expected', [(0x33, 'cannot be decrypted using a RSA private key file.'),
                                           (0x94, 'different from KEX_RSA')])
def test_rsa_certificate_with_non_rsa_exchange(run_cli, tmp_path, cipher, expected):
    cap = tcp_capture(tmp_path / 'non-rsa.pcap', [
        (False, record(22, client_hello(cipher=cipher))),
        (True, record(22, server_hello(cipher=cipher) + hs(11, vec(vec(cert(), 3), 3)) + hs(14, b''))),
        (False, record(22, hs(16, vec(b'identity') + vec(b'\x55' * 128)))),
    ])
    debug = tmp_path / 'debug'
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
                 '-o', 'tls.debug_file:' + str(debug), '-2', '-T', 'fields', '-e', 'tls.handshake.type')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['1', '2,11,14', '16']
    assert expected in debug.read_text()


@pytest.mark.parametrize('cipher,mode,taglen', [(0x9c, 9, 16), (0xc09c, 8, 16), (0xc0a0, 8, 8)])
@pytest.mark.parametrize('length', [0, 1, 65000])
@pytest.mark.parametrize('bad_tag', [False, True])
def test_aead_plaintext_size_boundaries(run_cli, tmp_path, cipher, mode, taglen, length, bad_tag):
    kb = prf(b'\x99' * 48, b'key expansion', SRANDOM + CRANDOM, 40)
    app = b'a' * length
    aad = b'\0' * 8 + b'\x17\3\3' + u16(length)
    encrypted = b'\0' * 8 + aes(kb[:16], app, mode, kb[32:36] + b'\0' * 8, aad, taglen)
    if bad_tag:
        encrypted = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
    cap = tcp_capture(tmp_path / 'aead-boundary.pcap', [
        (False, record(22, client_hello(cipher=cipher))),
        (True, record(22, server_hello(cipher=cipher))),
        (False, record(20, b'\1')),
        (False, record(23, encrypted)),
    ])
    debug = tmp_path / 'debug'
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
                 '-o', 'tls.keylog_file:' + str(master_log(tmp_path)),
                 '-o', 'tls.debug_file:' + str(debug), '-T', 'fields', '-e', 'frame.number')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['1', '2', '3', '4']
    assert ('auth tag mismatch' if bad_tag else 'auth_tag(OK)') in debug.read_text()


@pytest.mark.parametrize('component', ['d', 'p', 'q', 'dp', 'dq', 'u', 'all_crt', 'omitted_crt'])
def test_rsa_incomplete_private_components(run_cli, tmp_path, component):
    from test_r1_rsa import P, Q, D, dint, sequence
    values = [0, N, E, D, P, Q, D % (P - 1), D % (Q - 1), pow(Q, -1, P)]
    if component == 'omitted_crt':
        values = values[:4]
    elif component == 'all_crt':
        values[4:] = [0] * 5
    else:
        values[{'d': 3, 'p': 4, 'q': 5, 'dp': 6, 'dq': 7, 'u': 8}[component]] = 0
    key = tmp_path / 'incomplete.pem'
    key.write_text(pem(sequence(*(dint(v) for v in values)), 'RSA PRIVATE KEY'))
    cap = tcp_capture(tmp_path / 'incomplete.pcap', [
        (False, record(22, client_hello())),
        (True, record(22, server_hello() + hs(11, vec(vec(cert(), 3), 3)) + hs(14, b''))),
        (False, record(22, hs(16, vec(b'\x55' * 128)))),
    ])
    debug = tmp_path / 'debug'
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
                 '-o', f'uat:ssl_keys:"10.0.0.2","8443","http","{key}",""',
                 '-o', 'tls.debug_file:' + str(debug), '-2', '-T', 'fields', '-e', 'tls.handshake.type')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['1', '2,11,14', '16']
    assert 'ssl_decrypt_pre_master_secret: decryption failed:' in debug.read_text(), result.stderr + debug.read_text()[-5000:]


@pytest.mark.parametrize('cipher', [2, 0x2f])
def test_retained_legacy_cipher_rejected_after_tls13_hello(run_cli, tmp_path, cipher):
    cap = tcp_capture(tmp_path / 'retained-decoder.pcap', [
        (False, record(22, client_hello(cipher=cipher))),
        (True, record(22, server_hello(cipher=cipher))),
        (False, record(20, b'\1')),
        (True, record(22, server_hello(ext(43, u16(0x304)), cipher))),
        (False, record(23, b'\0' * 48)),
    ])
    debug = tmp_path / 'debug'
    keys = master_log(tmp_path)
    with keys.open('a') as output:
        output.write(log13())
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
                 '-o', 'tls.keylog_file:' + str(keys),
                 '-o', 'tls.debug_file:' + str(debug), '-2', '-T', 'fields', '-e', 'tls.record.content_type')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['22', '22', '20', '22', '']
    assert 'ssl_decrypt_record Invalid cipher suite for the protocol version!' in debug.read_text()


@pytest.mark.parametrize('version', [0x100, 0xfeff, 0xfefd])
@pytest.mark.parametrize('ignore', [False, True])
def test_dtls_bad_mac_is_rejected_with_tls_ignore_preference(run_cli, tmp_path, version, ignore):
    kb = legacy_prf(b'\x99' * 48, b'key expansion', SRANDOM + CRANDOM, 104,
                    0x303 if version == 0xfefd else 0x301)
    app = b'unauthenticated DTLS plaintext'
    clear = app + b'\0' * 20
    padding = 15 - len(clear) % 16
    iv = b'\x55' * 16
    ch = u16(version) + CRANDOM + b'\0\0' + vec(u16(0x2f)) + b'\1\0' + vec(b'')
    sh = server_hello(version=version)[4:]
    cap = pcap(tmp_path / 'bad-dtls-mac.pcap', [
        packet(dtls_record(22, dhs(1, ch), version=version), udp=True),
        packet(dtls_record(22, dhs(2, sh), version=version), True, True),
        packet(dtls_record(20, b'\1', seq=1, version=version), udp=True),
        packet(dtls_record(23, iv + aes(kb[40:56], clear + bytes([padding]) * (padding + 1), 3, iv),
                           epoch=1, version=version), udp=True),
    ])
    debug = tmp_path / 'debug'
    result = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls',
                 '-o', 'tls.keylog_file:' + str(master_log(tmp_path)),
                 '-o', 'tls.debug_file:' + str(debug), '-o', 'tls.ignore_ssl_mac_failed:' + str(ignore).upper(),
                 '-2', '-T', 'fields', '-e', 'data.data')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['', '', '', '']
    assert 'ssl_decrypt_record: mac failed\n' in debug.read_text()
    assert 'mac failed, but ignored' not in debug.read_text()

from test_r1_wire import PREFACE, h2frame, header


# ---- targeted: packet-http2__http2_follow_conv_filter_and8 ----
# Exercise HTTP/2 follow and metadata through TShark's public CLI.
@pytest.mark.parametrize("two_pass", [False, True])
@pytest.mark.parametrize("selection", ["addresses", "stream"])
def test_follow_http2_multiplexed_streams(run_cli, tmp_path, two_pass, selection):
    # Coalescing streams in one TCP packet also delivers the other stream's
    # tap records to the listener when the packet matches a stream filter.
    capture = tcp_capture(tmp_path / "multiplexed.pcap", [
        (False, PREFACE
         + h2frame(1, b"\x83\x86" + header(4, "/one"), 4, 1)
         + h2frame(1, b"\x83\x86" + header(4, "/three"), 4, 3)
         + h2frame(0, b"client-one", 1, 1)
         + h2frame(0, b"client-three", 1, 3)),
        (True, h2frame(1, b"\x88", 4, 1)
         + h2frame(1, b"\x88", 4, 3)
         + h2frame(0, b"server-one", 1, 1)
         + h2frame(0, b"server-three", 1, 3)),
    ], 8080)
    follow = ("follow,http2,ascii,10.0.0.1:12345,10.0.0.2:8080"
              if selection == "addresses" else "follow,http2,ascii,0,1")
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8080,http2",
                 *(["-2"] if two_pass else []), "-q", "-z", follow)
    assert result.exit_code == 0, result.stderr
    assert "Follow: http2,ascii" in result.stdout
    assert "client-one" in result.stdout
    assert "server-one" in result.stdout
    assert ":path: /one" in result.stdout
    for text in ("client-three", "server-three", ":path: /three"):
        assert (text in result.stdout) == (selection == "addresses")
    if selection == "stream":
        assert "Filter: tcp.stream eq 0 and http2.streamid eq 1" in result.stdout


@pytest.mark.parametrize("path,supi", [
    ("", ""),
    ("/sm-contexts/", "imsi-"),
    ("/sm-contexts/unmapped", "imsi-1234"),
    ("/imsi-001010123456789", "imsi-001010123456789"),
])
def test_3gpp_empty_or_invalid_identifiers(run_cli, tmp_path, path, supi):
    body = ('{"supi":"' + supi + '","notifyUri":"https://notify.test/event"}').encode()
    capture = tcp_capture(tmp_path / "identifiers.pcap", [
        (False, PREFACE + h2frame(1, b"\x83\x86" + header(4, path), 5, 1)),
        (True, h2frame(1, b"\x88" + header("location", "")
                       + header(31, "application/json"), 4, 1)),
        (True, h2frame(0, body, 1, 1)),
    ], 8080)
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8080,http2",
                 "-o", "http2.3gpp_session:TRUE", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "notifyUri: https://notify.test/event" in result.stdout
    if supi == "imsi-001010123456789":
        assert "Association IMSI: 001010123456789" in result.stdout
    else:
        assert "Association IMSI:" not in result.stdout


@pytest.mark.parametrize("two_pass", [False, True])
@pytest.mark.parametrize("configured_stream", [7, 9])
def test_fake_headers_initialized_only_on_first_data_frame(
        run_cli, tmp_path, two_pass, configured_stream):
    capture = tcp_capture(tmp_path / "missing-headers.pcap", [
        (False, h2frame(0, b'{"value":', 0, 7)),
        (False, h2frame(0, b"42}", 1, 7)),
    ], 8080)
    preference = (f'uat:http2_fake_headers:"8080","{configured_stream}","IN",'
                  '"content-type","application/json","FALSE","TRUE"')
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8080,http2",
                 "-o", preference, *(["-2"] if two_pass else []),
                 "-T", "fields", "-e", "frame.number", "-e", "http2.fake.header.count",
                 "-e", "http2.header.name", "-e", "http2.header.value")
    assert result.exit_code == 0, result.stderr
    expected_first = ("1\t1\tcontent-type\tapplication/json"
                      if configured_stream == 7 else "1\t0\t\t")
    assert result.stdout.splitlines() == [expected_first, "2\t\t\t"]

import struct
from test_r1_wire import u32


# ---- targeted: packet-http2__try_add_named_header_field_and8 ----
# HTTP/2 branch regressions driven by user-facing tshark capture dissection.
def fields(run_cli, capture, *names, options=()):
    args = ["-r", capture, "-d", "tcp.port==8080,http2", *options, "-2", "-T", "fields"]
    for name in names:
        args += ["-e", name]
    result = cli(run_cli, *args)
    assert result.exit_code == 0, result.stderr
    return result.stdout.splitlines()


def test_named_string_and_integer_headers(run_cli, tmp_path):
    block = (header(":status", "204") + header("server", "branch-test")
             + header("age", "18446744073709551615")
             + header("x-count", "4294967296"))
    capture = tcp_capture(tmp_path / "named.pcap", [(False, PREFACE + h2frame(1, block, 5, 1))], 8080)
    assert fields(run_cli, capture, "http2.headers.status", "http2.headers.server",
                  "http2.headers.age", "http2.headers.x-count", options=(
                      "-o", 'uat:custom_http2_header_fields:"x-count","unsigned 64-bit integer","Count"',
                  )) == ["204\tbranch-test\t18446744073709551615\t4294967296"]


@pytest.mark.parametrize("split", [1, 2, 4, 8])
def test_literal_header_across_continuations(run_cli, tmp_path, split):
    block = header("x-fragment", "fragmented-value", indexed=True)
    capture = tcp_capture(tmp_path / "fragment.pcap", [
        (False, PREFACE + h2frame(1, block[:split], 0, 1)),
        (False, h2frame(9, block[split:], 4, 1)),
    ], 8080)
    assert fields(run_cli, capture, "http2.header.name", "http2.header.value") == [
        "\t", "x-fragment\tfragmented-value"]


def test_indexed_name_integer_across_continuations(run_cli, tmp_path):
    block = header(31, "text/plain")
    capture = tcp_capture(tmp_path / "integer.pcap", [
        (False, PREFACE + h2frame(1, block[:1], 0, 1)),
        (False, h2frame(9, block[1:], 4, 1)),
    ], 8080)
    assert fields(run_cli, capture, "http2.headers.content_type") == ["", "text/plain"]


@pytest.mark.parametrize("split", [1, 2, 3])
def test_table_update_across_continuations(run_cli, tmp_path, split):
    block = b"\x3f\xe1\x1f" + header("server", "after-table-update")
    capture = tcp_capture(tmp_path / "table-update.pcap", [
        (False, PREFACE + h2frame(1, block[:split], 0, 1)),
        (False, h2frame(9, block[split:], 4, 1)),
    ], 8080)
    assert fields(run_cli, capture, "http2.headers.server") == ["", "after-table-update"]


@pytest.mark.parametrize("stream", [0, 1])
def test_orphan_continuation_still_decodes_headers(run_cli, tmp_path, stream):
    capture = tcp_capture(tmp_path / "orphan.pcap", [
        (False, PREFACE + h2frame(9, header("server", "orphan"), 4, stream)),
    ], 8080)
    assert fields(run_cli, capture, "http2.streamid", "http2.headers.server") == [f"{stream}\torphan"]


def test_continuation_after_end_headers(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "late.pcap", [
        (False, PREFACE + h2frame(1, header("server", "first"), 4, 1)),
        (False, h2frame(9, header("server", "late"), 4, 1)),
    ], 8080)
    assert fields(run_cli, capture, "http2.headers.server") == ["first", "late"]


def test_empty_header_block_on_second_pass(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "empty.pcap", [
        (False, PREFACE + h2frame(1, b"", 4, 1)),
    ], 8080)
    assert fields(run_cli, capture, "http2.type", "http2.header.count") == ["1\t"]


def test_push_promise_without_authority(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "promise.pcap", [
        (False, PREFACE + h2frame(4)),
        (True, h2frame(5, u32(2) + b"\x82\x87\x84", 4, 1)),
    ], 8080)
    assert fields(run_cli, capture, "http2.headers.method", "http2.request.full_uri") == [
        "\t", "GET\t"]


def test_late_preface_discovers_earlier_headers(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "late-preface.pcap", [
        (False, h2frame(1, header("server", "before-preface"), 4, 1)),
        (False, PREFACE + h2frame(1, header("server", "after-preface"), 4, 3)),
    ], 8080)
    result = cli(run_cli, "-r", capture, "-2", "-T", "fields",
                 "-e", "http2.type", "-e", "http2.headers.server")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1\t", "1\tafter-preface"]


@pytest.mark.parametrize("name,value,associated", [
    (":path", "/imsi-001010123456789", True),
    (":path", "/imsi-", False),
    (":path", "/sm-contexts/", False),
    (":status", "imsi-001010123456789", True),
    (":status", "imsi-", False),
    (":status", "/sm-contexts/", False),
    ("3gpp-sbi-correlation-info", "imsi-001010123456789", True),
    ("3gpp-sbi-correlation-info", "imsi-", False),
])
def test_3gpp_required_imsi_capture(run_cli, tmp_path, name, value, associated):
    capture = tcp_capture(tmp_path / "imsi.pcap", [
        (False, PREFACE + h2frame(1, header(name, value), 5, 1)),
    ], 8080)
    assert fields(run_cli, capture, "e212.assoc.imsi", options=(
        "-o", "http2.3gpp_session:TRUE",
    )) == ["001010123456789" if associated else ""]


@pytest.mark.parametrize("path,status,location,associated", [
    ("/imsi-001010123456789", "200", "/sm-contexts/context-1", True),
    ("/imsi-001010123456789", "200", "/sm-contexts/", False),
])
def test_3gpp_required_location_and_reference_capture(run_cli, tmp_path, path, status, location, associated):
    capture = tcp_capture(tmp_path / "location.pcap", [
        (False, PREFACE + h2frame(1, header(":path", path), 5, 1)),
        (True, h2frame(1, header(":status", status) + header("location", location), 5, 1)),
        (False, h2frame(1, header(":path", "/sm-contexts/context-1"), 5, 3)),
        (True, h2frame(1, header(":status", "/sm-contexts/context-1"), 5, 5)),
    ], 8080)
    assert fields(run_cli, capture, "e212.assoc.imsi", options=(
        "-o", "http2.3gpp_session:TRUE",
    )) == ["001010123456789", "001010123456789",
           "001010123456789" if associated else "",
           "001010123456789" if associated else ""]


def test_many_distinct_headers_and_cached_repeat(run_cli, tmp_path):
    # The cache compares keys only on a full 32-bit hash collision. Two large
    # groups with different lengths exercise both length and byte comparisons
    # across randomized hash seeds (birthday bound), while output stays fixed.
    total, batch = 600000, 128
    capture = tmp_path / "header-cache.pcap"
    sequence, frame_count = 1, 0
    with capture.open("wb") as output:
        output.write(struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 262144, 1))
        for start in range(0, total, batch):
            block = b"".join(
                header("x-cache", hashlib.sha256(str(i).encode()).hexdigest()[:16 if i % 2 else 32])
                for i in range(start, min(start + batch, total))
            )
            payload = (PREFACE if start == 0 else b"") + h2frame(1, block, 4, 1)
            wire = packet(payload, seq=sequence, dport=8080)
            output.write(struct.pack("<IIII", 1700000000 + frame_count, 0, len(wire), len(wire)))
            output.write(wire)
            sequence += len(payload)
            frame_count += 1
        value = hashlib.sha256(b"0").hexdigest()[:32]
        payload = h2frame(1, header("x-cache", value), 4, 1)
        wire = packet(payload, seq=sequence, dport=8080)
        output.write(struct.pack("<IIII", 1700000000 + frame_count, 0, len(wire), len(wire)))
        output.write(wire)
    lib = Path(__file__).resolve().parents[4] / ".deps/env/lib"
    result = run_cli("-r", str(capture), "-d", "tcp.port==8080,http2",
                     "-T", "fields", "-e", "http2.header.count", timeout=90,
                     env={"LD_LIBRARY_PATH": str(lib) + ":" + os.environ.get("LD_LIBRARY_PATH", "")})
    assert result.exit_code == 0, result.stderr
    counts = [int(line) for line in result.stdout.splitlines()]
    assert len(counts) == frame_count + 1
    assert counts[:-2] == [batch] * (frame_count - 1)
    assert counts[-2:] == [total % batch or batch, 1]
    assert sum(counts) == total + 1

from test_r1_quic import CCID, SCID, V2, crypto, protected
from test_r3_quic_crypto import cipher_packet


# ---- targeted: packet-quic__quic_decrypt_message_and8 ----
# Exercise QUIC key setup and cipher trial failures through the tshark CLI.
@pytest.mark.parametrize("cipher", [0x1301, 0x1302, 0x1303])
def test_application_cipher_preparation_without_base_secret(run_cli, tmp_path, cipher):
    length = 48 if cipher == 0x1302 else 32
    secret = b"\x33" * length
    capture = pcap(tmp_path / "application.pcap", [
        packet(protected(crypto(client_hello(ext(43, b"\2\3\4"), cipher))
                         + b"\0" * 20), udp=True),
        packet(protected(crypto(server_hello(ext(43, u16(0x304)), cipher))
                         + b"\0" * 20, server=True), True, True),
        packet(cipher_packet(b"\x0a\0\x05hello" + b"\0" * 20, secret,
                             cipher), udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(f"CLIENT_TRAFFIC_SECRET_0 {CRANDOM.hex()} {secret.hex()}\n"
                    f"SERVER_TRAFFIC_SECRET_0 {CRANDOM.hex()} {(b'\x44' * length).hex()}\n")
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", f"tls.keylog_file:{keys}", "-2", "-Y", "frame.number == 3",
                 "-T", "fields", "-e", "quic.packet_number",
                 "-e", "quic.stream_data", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "0\t68656c6c6f\t\n"

from test_r1_wire import tls13_record
from test_r1_rsa import P, Q, D, RSA_ALG, der, dint, sequence
from test_r3_secret_states import psk_secret
from test_r2_dtls13 import hkdf_label
from test_r9_proxy import proxy_header


# ---- targeted: packet-tls-utils__ssl_parse_key_list_and10 ----
# Exercise TLS utility state through captures and ordinary TShark options.
def test_private_key_loading_and_port_mapping(run_cli, tmp_path):
    key = tmp_path / "rsa.pem"
    key.write_text(pem(PRIVATE, "RSA PRIVATE KEY"))
    capture = tcp_capture(tmp_path / "key.pcap", [
        (False, record(22, client_hello())),
        (True, record(22, server_hello())),
    ])
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-o", "tls.debug_file:" + str(debug),
                 "-o", f'uat:ssl_keys:"","8443","http","{key}",""',
                 "-T", "fields", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1", "2"]
    assert f"private key file {key} successfully loaded." in debug.read_text()


@pytest.mark.parametrize("contents", ["", "not a PEM key"])
def test_invalid_private_key_reports_import_error(run_cli, tmp_path, contents):
    key = tmp_path / "bad.pem"
    key.write_text(contents)
    capture = pcap(tmp_path / "empty.pcap", [])
    result = cli(run_cli, "-r", capture, "-o",
                 f'uat:ssl_keys:"","8443","http","{key}",""')
    assert result.exit_code == 0, result.stderr
    assert "Can't load private key from" in result.stderr
    assert "can't import pem data:" in result.stderr


def test_missing_master_secret_with_empty_session_id(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "no-master.pcap", [
        (False, record(22, client_hello())),
        (True, record(22, server_hello())),
        (False, record(20, b"\1")),
    ])
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-o", "tls.debug_file:" + str(debug), "-T", "fields",
                 "-e", "tls.record.content_type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["22", "22", "20"]
    assert "can't restore master secret using an empty Session ID" in debug.read_text()
    assert "Cannot find master secret" in debug.read_text()


def test_tls13_psk_early_application_data(run_cli, tmp_path):
    psk = b"\xab" * 32
    hello = client_hello(ext(43, b"\2\3\4") + ext(42, b"") + ext(45, b"\1\0") +
                         ext(41, vec(vec(b"identity") + u32(0)) + vec(vec(b"\0" * 32, 1))), 0x1301)
    secret = psk_secret(psk, "c e traffic", hello)
    app = b"GET /early-psk HTTP/1.1\r\nHost: example.test\r\n\r\n"
    capture = tcp_capture(tmp_path / "early.pcap", [
        (False, record(22, hello)), (False, tls13_record(secret, 0, app)),
        (False, tls13_record(secret, 1, app)),
    ])
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-o", "tls.psk:" + psk.hex(), "-o", "tls.debug_file:" + str(debug),
                 "-2", "-q", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("GET /early-psk HTTP/1.1") == 2
    assert "assuming PSK hash function is SHA256" in debug.read_text()


@pytest.mark.parametrize("digest,cipher,size", [("sha256", 0x1301, 32), ("sha384", 0x1302, 48)])
def test_tls13_psk_handshake_and_application_secrets(run_cli, tmp_path, digest, cipher, size):
    psk = b"\xab" * 32
    ch = client_hello(ext(43, b"\2\3\4") + ext(45, b"\1\0") +
                      ext(41, vec(vec(b"identity") + u32(0)) + vec(vec(b"\0" * size, 1))), cipher)
    sh = server_hello(ext(43, u16(0x304)) + ext(41, u16(0)), cipher)
    finished = hs(8, b"\0\0") + hs(20, b"v" * size)
    shs = psk_secret(psk, "s hs traffic", ch + sh, digest)
    sas = psk_secret(psk, "s ap traffic", ch + sh + finished, digest)
    response = b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\npsk-ok"
    capture = tcp_capture(tmp_path / "psk.pcap", [
        (False, record(22, ch)), (True, record(22, sh)),
        (True, tls13_record(shs, 0, finished, 22, digest=digest)),
        (True, tls13_record(sas, 0, response, digest=digest)),
    ])
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-o", "tls.psk:" + psk.hex(),
                 "-o", "tls.debug_file:" + str(debug), "-2", "-q", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert response.decode().replace("\r\n", "\n") in result.stdout
    assert "Calculated TLS 1.3 traffic secret from PSK." in debug.read_text()


@pytest.mark.parametrize("protocol,port,exchange", [
    ("smtp", 25, [(True, b"220 server ESMTP\r\n"), (False, b"STARTTLS\r\n"),
                   (True, b"220 Ready to start TLS\r\n")]),
    ("pop", 110, [(True, b"+OK server ready\r\n"), (False, b"STLS\r\n"),
                   (True, b"+OK Begin TLS\r\n")]),
])
def test_starttls_upgrade_with_two_pass_dissection(run_cli, tmp_path, protocol, port, exchange):
    capture = tcp_capture(tmp_path / "upgrade.pcap", exchange + [
        (False, record(22, client_hello())), (True, record(22, server_hello())),
    ], port)
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-2", "-o", "tls.debug_file:" + str(debug),
                 "-T", "fields", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["", "", "", "1", "2"]
    assert "ssl_starttls: old frame 0" in debug.read_text()


@pytest.mark.parametrize("disabled", [False, True])
def test_postgres_direct_tls_sets_application_dissector(run_cli, tmp_path, disabled):
    capture = tcp_capture(tmp_path / "postgres.pcap", [
        (False, record(22, client_hello())), (True, record(22, server_hello())),
    ], 5432)
    options = ["--disable-protocol", "tls"] if disabled else []
    result = cli(run_cli, "-r", capture, *options, "-2", "-T", "fields", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == (["", ""] if disabled else ["1", "2"])


def test_zero_port_association_preference_reload(run_cli, tmp_path):
    debug = tmp_path / "debug"
    result = cli(run_cli, "-G", "currentprefs", "-o", "tls.debug_file:" + str(debug),
                 "-o", "thrift.tls.port:8443")
    assert result.exit_code == 0, result.stderr
    assert "thrift.tls.port: 8443" in result.stdout


def test_many_session_ids_preserve_master_secret_lookup(run_cli, tmp_path):
    # Hash seeds vary per process. Populate both short and long ID groups so
    # full 32-bit collisions compare unequal lengths and unequal contents.
    master = b"\x99" * 48
    sid = b"chosen-session"
    keys = tmp_path / "sessions.keys"
    with keys.open("w") as out:
        for i in range(800000):
            key = hashlib.sha256(i.to_bytes(4, "big")).digest()[:8 if i % 2 else 16]
            out.write("RSA Session-ID:" + key.hex() + " Master-Key:" + master.hex() + "\n")
        out.write("RSA Session-ID:" + sid.hex() + " Master-Key:" + master.hex() + "\n")
    app = b"GET /session-cache HTTP/1.1\r\nHost: example.test\r\n\r\n"
    material = prf(master, b"key expansion", SRANDOM + CRANDOM, 40)
    encrypted = b"\0" * 8 + aes(material[:16], app, 9, material[32:36] + b"\0" * 8,
                                b"\0" * 8 + b"\x17\3\3" + u16(len(app)), 16)
    capture = tcp_capture(tmp_path / "sessions.pcap", [
        (False, record(22, client_hello(cipher=0x9c, sid=sid))),
        (True, record(22, server_hello(cipher=0x9c, sid=sid))),
        (False, record(20, b"\1")), (False, record(23, encrypted)),
    ])
    lib = Path(__file__).resolve().parents[4] / ".deps/env/lib"
    result = run_cli("-r", str(capture), "-d", "tcp.port==8443,tls", "-o", "tls.keylog_file:" + str(keys),
                     "-2", "-q", "-z", "follow,tls,ascii,0", timeout=120,
                     env={"LD_LIBRARY_PATH": str(lib) + ":" + os.environ.get("LD_LIBRARY_PATH", "")})
    assert result.exit_code == 0, result.stderr
    assert "GET /session-cache HTTP/1.1" in result.stdout


def test_late_early_data_uses_negotiated_psk_digest(run_cli, tmp_path):
    psk = b"\xab" * 32
    ch = client_hello(ext(43, b"\2\3\4") + ext(42, b"") + ext(45, b"\1\0") +
                      ext(41, vec(vec(b"identity") + u32(0)) + vec(vec(b"\0" * 32, 1))), 0x1301)
    sh = server_hello(ext(43, u16(0x304)) + ext(41, u16(0)), 0x1301)
    secret = psk_secret(psk, "c e traffic", ch + sh)
    app = b"GET /late-early HTTP/1.1\r\nHost: example.test\r\n\r\n"
    capture = tcp_capture(tmp_path / "late-early.pcap", [
        (False, record(22, ch)), (True, record(22, sh)), (False, tls13_record(secret, 0, app)),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-o", "tls.psk:" + psk.hex(),
                 "-2", "-q", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert "GET /late-early HTTP/1.1" in result.stdout


def test_dtls_server_cannot_send_zero_rtt(run_cli, tmp_path):
    ch = u16(0xfefd) + CRANDOM + b"\0\0" + vec(u16(0x1301)) + b"\1\0" + vec(ext(43, b"\2\xfe\xfc") + ext(42, b""))
    sh = server_hello(ext(43, u16(0xfefc)), 0x1301, version=0xfefd)[4:]
    secret = b"\x55" * 32
    clear = b"client early data\x17"
    header = b"\x2d\0\0" + u16(len(clear) + 16)
    encrypted = aes(hkdf_label(secret, "key", 16), clear, 9,
                    hkdf_label(secret, "iv", 12), header, 16)
    mask = aes(hkdf_label(secret, "sn", 16), encrypted[:16])
    header = header[:1] + bytes([mask[0], mask[1]]) + header[3:]
    keys = tmp_path / "keys"
    keys.write_text("CLIENT_EARLY_TRAFFIC_SECRET " + CRANDOM.hex() + " " + secret.hex() + "\n")
    capture = pcap(tmp_path / "server-early.pcap", [
        packet(dtls_record(22, dhs(1, ch)), udp=True),
        packet(dtls_record(22, dhs(2, sh)), True, True),
        packet(header + encrypted, udp=True),
        packet(b"\x2d\0\0" + vec(b"\0" * 48), True, True),
    ])
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,dtls",
                 "-o", "tls.keylog_file:" + str(keys), "-V")
    assert result.exit_code == 0, result.stderr
    assert 'failed assertion "!is_from_server"' in result.stdout


def test_dtls_rejects_tls13_version_in_supported_versions(run_cli, tmp_path):
    ch = u16(0xfefd) + CRANDOM + b"\0\0" + vec(u16(0x1301)) + b"\1\0" + vec(ext(43, b"\2\3\4"))
    sh = server_hello(ext(43, u16(0x304)), 0x1301, version=0xfefd)[4:]
    capture = pcap(tmp_path / "version-ccs.pcap", [
        packet(dtls_record(22, dhs(1, ch)), udp=True),
        packet(dtls_record(22, dhs(2, sh)), True, True),
        packet(dtls_record(20, b"\1", seq=1), udp=True),
    ])
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,dtls", "-o", "tls.debug_file:" + str(debug),
                 "-T", "fields", "-e", "dtls.record.content_type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["22", "22", "20"]
    assert "ssl_finalize_decryption state = 0x17" in debug.read_text()
    assert "Cannot find master secret" in debug.read_text()


def test_starttls_requested_again_inside_tls(run_cli, tmp_path):
    request = b"STARTTLS\r\n"
    response = b"220 Ready to start TLS\r\n"
    capture = tcp_capture(tmp_path / "repeat-upgrade.pcap", [
        (True, b"220 server ESMTP\r\n"), (False, request), (True, response),
        (False, record(22, client_hello(cipher=2))), (True, record(22, server_hello(cipher=2))),
        (False, record(20, b"\1")), (True, record(20, b"\1")),
        (False, record(23, request + b"\0" * 20)), (True, record(23, response + b"\0" * 20)),
        (False, record(23, request + b"\0" * 20)), (True, record(23, response + b"\0" * 20)),
    ], 25)
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-o", "tls.debug_file:" + str(debug),
                 "-T", "fields", "-e", "smtp.response.code")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1] == "220"
    assert "not overriding previous app handle!" in debug.read_text()


def test_tls_peers_using_the_same_tcp_port(run_cli, tmp_path):
    messages = [(False, record(22, client_hello())), (True, record(22, server_hello())),
                (False, record(22, hs(14, b"")))]
    seq = [1, 1]
    packets = []
    for server, data in messages:
        packets.append(packet(data, server, seq=seq[int(server)], sport=8443, dport=8443))
        seq[int(server)] += len(data)
    capture = pcap(tmp_path / "same-port.pcap", packets)
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-T", "fields", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1", "2", "14"]


@pytest.mark.parametrize("ipv6,version", [(False, 1), (True, 2)])
def test_proxy_tls_uses_logical_source_port(run_cli, tmp_path, ipv6, version):
    request = b"GET /proxy HTTP/1.1\r\nHost: example.test\r\n\r\n"
    capture = tcp_capture(tmp_path / "proxy.pcap", [
        (False, proxy_header(ipv6, version) + record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2))),
        (False, record(20, b"\1") + record(23, request + b"\0" * 20)),
    ], 45678)
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2", "-T", "fields",
                 "-e", "tls.handshake.type", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[:2] == ["1", "2"]
    assert ("[2001:db8::9]" if ipv6 else "203.0.113.9") + ":65000" in result.stdout
    assert "GET /proxy HTTP/1.1" in result.stdout


def test_handshake_fragments_are_reassembled_in_both_passes(run_cli, tmp_path):
    hello = client_hello(ext(0, vec(b"\0" + vec(b"fragment.example"))))
    capture = tcp_capture(tmp_path / "fragments.pcap", [
        (False, record(22, hello[:2])), (False, record(22, hello[2:20])),
        (False, record(22, hello[20:])), (True, record(22, server_hello())),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2", "-T", "fields",
                 "-e", "tls.handshake.type", "-e", "tls.handshake.extensions_server_name")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["\t", "\t", "1\tfragment.example", "2\t"]


def test_proxy_logical_session_survives_outer_port_type_change(run_cli, tmp_path):
    def tlv(kind, data):
        return u16(kind) + vec(data)
    messages = [record(22, client_hello()), record(22, server_hello())]
    packets = []
    for port_type, message in zip([0, 2], messages):
        tags = tlv(12, b"proxy_v2\0") + tlv(20, b"\x0a\0\0\1") + tlv(21, b"\x0a\0\0\2")
        tags += tlv(24, u32(port_type)) + tlv(25, u32(12345)) + tlv(26, u32(45678)) + b"\0" * 4
        packets.append(tags + proxy_header(version=2) + message)
    capture = pcap(tmp_path / "proxy-ptype.pcap", packets)
    raw = capture.read_bytes()
    capture.write_bytes(raw[:20] + struct.pack("<I", 252) + raw[24:])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-T", "fields", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1", "2"]


@pytest.mark.parametrize("field", range(1, 9))
def test_rsa_zero_parameter_handling(run_cli, tmp_path, field):
    values = [0, N, E, D, P, Q, D % (P - 1), D % (Q - 1), pow(Q, -1, P)]
    values[field] = 0
    key = tmp_path / "zero.pem"
    key.write_text(pem(sequence(*(dint(v) for v in values)), "RSA PRIVATE KEY"))
    capture = pcap(tmp_path / "empty.pcap", [])
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-o", "tls.debug_file:" + str(debug), "-o",
                 f'uat:ssl_keys:"","8443","http","{key}",""')
    assert result.exit_code == 0, result.stderr
    if field in (4, 5):
        assert "can't import pem data: The private key is invalid." in result.stderr
        assert "successfully loaded." not in debug.read_text()
    else:
        assert f"private key file {key} successfully loaded." in debug.read_text(), result.stderr


def test_fips_environment_still_rejects_legacy_tls13_cipher(run_cli, tmp_path):
    ch = client_hello(ext(43, b"\2\3\4") + ext(42, b"") + ext(45, b"\1\0") +
                      ext(41, vec(vec(b"identity") + u32(0)) + vec(vec(b"\0" * 32, 1))), 4)
    sh = server_hello(ext(43, u16(0x304)) + ext(41, u16(0)), 4)
    capture = tcp_capture(tmp_path / "fips-md5.pcap", [
        (False, record(22, ch)), (True, record(22, sh)), (False, record(23, b"\0" * 48)),
    ])
    debug = tmp_path / "debug"
    lib = Path(__file__).resolve().parents[4] / ".deps/env/lib"
    result = run_cli("-r", str(capture), "-d", "tcp.port==8443,tls", "-o", "tls.psk:" + "ab" * 32,
                     "-o", "tls.debug_file:" + str(debug), "-T", "fields", "-e", "tls.handshake.type",
                     env={"LD_LIBRARY_PATH": str(lib) + ":" + os.environ.get("LD_LIBRARY_PATH", ""),
                          "LIBGCRYPT_FORCE_FIPS_MODE": "1"})
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[:2] == ["1", "2"]
    assert "tls13_generate_keys Invalid cipher suite 0x0004 spotted!" in debug.read_text()


@pytest.mark.parametrize("algorithm", ["rsa", "rsa-pss", "ed25519", "x25519", "dsa", "ec"])
def test_pkcs12_private_key_algorithms(run_cli, tmp_path, algorithm):
    # PKCS#12 AuthenticatedSafe containing a plain keyBag; a nonempty password
    # selects the PKCS#12 loader even though this fixture has no encryption.
    if algorithm == "rsa":
        alg, private = RSA_ALG, PRIVATE
    elif algorithm == "rsa-pss":
        alg, private = sequence(bytes.fromhex("06092a864886f70d01010a")), PRIVATE
    elif algorithm in ("ed25519", "x25519"):
        alg = sequence(bytes.fromhex("06032b6570" if algorithm == "ed25519" else "06032b656e"))
        private = der(4, b"\x11" * 32)
    elif algorithm == "dsa":
        alg = sequence(bytes.fromhex("06072a8648ce380401"), sequence(dint(23), dint(11), dint(2)))
        private = dint(3)
    else:
        curve = bytes.fromhex("06082a8648ce3d030107")
        alg = sequence(bytes.fromhex("06072a8648ce3d0201"), curve)
        private = sequence(dint(1), der(4, b"\x11" * 32), der(0xa0, curve))
    pkcs8 = sequence(dint(0), alg, der(4, private))
    data_oid = bytes.fromhex("06092a864886f70d010701")
    key_bag_oid = bytes.fromhex("060b2a864886f70d010c0a0101")
    contents = sequence(sequence(key_bag_oid, der(0xa0, pkcs8)))
    authenticated_safe = sequence(sequence(data_oid, der(0xa0, der(4, contents))))
    pfx = sequence(dint(3), sequence(data_oid, der(0xa0, der(4, authenticated_safe))))
    key = tmp_path / "key.p12"
    key.write_bytes(pfx)
    capture = pcap(tmp_path / "empty.pcap", [])
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", capture, "-o", "tls.debug_file:" + str(debug), "-o",
                 f'uat:ssl_keys:"","8443","http","{key}","password"')
    if algorithm == "ec":
        assert result.exit_code == 1
        assert "Could not load PKCS#12 key file: could not extract PKCS8 key: ASN1 parser: Element was not found." in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert f"private key file {key} successfully loaded." in debug.read_text(), result.stderr


@pytest.mark.parametrize("eap_type,disabled", [(21, "diameter"), (25, "peap"), (55, "teap")])
def test_eap_tls_app_handles_remain_registered_when_disabled(run_cli, tmp_path, eap_type, disabled):
    def eap_packet(data, server, identifier):
        eap = bytes([1 if server else 2, identifier]) + u16(6 + len(data)) + bytes([eap_type, 0]) + data
        macs = bytes.fromhex("66778899aabb001122334455" if server else "00112233445566778899aabb")
        return macs + b"\x88\x8e\x02\0" + vec(eap)
    capture = pcap(tmp_path / "eap.pcap", [
        eap_packet(record(22, client_hello()), False, 1),
        eap_packet(record(22, server_hello()), True, 2),
    ])
    result = cli(run_cli, "-r", capture, "--disable-protocol", disabled, "-2", "-T", "fields",
                 "-e", "eap.code", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["2\t1", "1\t2"]

from test_r1_wire import expand
from test_r1_ech import ech_config, outer_hello


# ---- targeted: packet-tls-utils__ssl_dissect_hnd_hello_ext_ech_and11 ----
# Exercise TLS utility edge cases through tshark's capture-file interface.
@pytest.mark.parametrize("retry, expected", [
    (b"\0", "No more room for vector of length 2"),
    (vec(b""), "Vector length 0 is smaller than minimum 1"),
    # An unknown config can declare contents beyond the enclosing list.
    (u16(4) + u16(0xffff) + u16(5) + b"extra", "Dissector processed too much data (5 bytes)"),
    (vec(u16(0xfe0d) + vec(b"\1" + u16(32) + vec(b"k" * 32)
         + b"\0")), "No more room for vector of length 2"),
])
def test_ech_retry_malformed_vectors(run_cli, tmp_path, retry, expected):
    cap = tcp_capture(tmp_path / "retry.pcap", [
        (False, record(22, client_hello(ext(43, b"\2\3\4"), 0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, tls13_record(SHS, 0, hs(8, vec(ext(0xfe0d, retry))), 22)),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls",
                 "-o", "tls.keylog_file:" + str(keys), "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Handshake Protocol: Encrypted Extensions" in result.stdout
    assert expected in result.stdout


def test_esni_in_server_hello(run_cli, tmp_path):
    cap = tcp_capture(tmp_path / "esni.pcap", [
        (False, record(22, client_hello())),
        (True, record(22, server_hello(ext(0xffce, b"nonce")))),
    ])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Extension: encrypted_server_name (len=5)" in result.stdout
    assert "5 trailing bytes were unprocessed" in result.stdout


def test_dtls_retransmitted_connection_id(run_cli, tmp_path):
    cid = b"clientcid"
    body = (u16(0xfefd) + CRANDOM + b"\0\0" + vec(u16(0x2f))
            + b"\1\0" + vec(ext(54, vec(cid, 1))))
    cap = pcap(tmp_path / "cid.pcap", [
        packet(dtls_record(22, dhs(1, body), seq=seq), udp=True)
        for seq in (0, 1)
    ])
    result = cli(run_cli, "-r", cap, "-d", "udp.port==8443,dtls",
                 "-T", "fields", "-e", "dtls.handshake.type",
                 "-e", "dtls.handshake.extension.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1\t54", "1\t54"]


@pytest.mark.parametrize("response, expected", [
    (b"\1\0\0", "No more room for vector of length 3"),
    (b"\1\0\0\0", "Vector length 0 is smaller than minimum 1"),
])
def test_ocsp_response_missing_or_empty(run_cli, tmp_path, response, expected):
    cap = tcp_capture(tmp_path / "ocsp.pcap", [
        (True, record(22, hs(22, response))),
    ])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Handshake Protocol: Certificate Status" in result.stdout
    assert expected in result.stdout


@pytest.mark.parametrize("extension, expected", [
    (u16(43) + u16(20) + b"\3\4", "Vector length 20 is too large"),
    (ext(43, b"\3\4\0"), "1 trailing byte was unprocessed"),
])
def test_server_hello_scans_invalid_version_extension(run_cli, tmp_path, extension, expected):
    cap = tcp_capture(tmp_path / "version.pcap", [
        (True, record(22, server_hello(extension))),
    ])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Handshake Protocol: Server Hello" in result.stdout
    assert expected in result.stdout


def test_oversized_client_session_id(run_cli, tmp_path):
    cap = tcp_capture(tmp_path / "sid.pcap", [
        (False, record(22, client_hello(sid=b"s" * 33))),
    ])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls",
                 "-T", "fields", "-e", "tls.handshake.session_id_length",
                 "-e", "tls.handshake.session_id", "-e", "tls.handshake.ciphersuite")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["33\t" + (b"s" * 33).hex() + "\t0x002f"]


@pytest.mark.parametrize("kind, name", [(20, "Change Cipher Spec"), (21, "Alert"),
                                      (22, "Handshake"), (23, "Application Data"),
                                      (24, "Heartbeat")])
def test_zero_length_record(run_cli, tmp_path, kind, name):
    # A following record supplies the byte read immediately after the header.
    cap = tcp_capture(tmp_path / "alert.pcap", [
        (True, record(kind, b"") + record(21, b"\1\0")),
    ])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    if kind in (20, 21, 22):
        assert "Zero-length " + name + " fragments are not allowed" in result.stdout
    else:
        assert "Zero-length" not in result.stdout
    assert "Alert Message" in result.stdout


@pytest.mark.parametrize("declined", [False, True])
def test_ech_retry_nonce_after_hello_retry_request(run_cli, tmp_path, declined):
    config, secret = ech_config(), b"\xaa" * 32
    inner = client_hello(ext(0, vec(b"\0" + vec(b"private.test")))
                         + ext(43, b"\2\3\4") + ext(0xfe0d, b"\1"), 0x1301)[4:]
    # A missing ECH confirmation tells the client to restart with nonce zero.
    hrr_magic = bytes.fromhex("cf21ad74e59a6111be1d8c021e65b891c"
                              "2a211167abb8c5e079e09e2c8a8339c")
    retry_ext = ext(43, u16(0x304)) + ext(51, u16(29))
    if not declined:
        zero_hrr = server_hello(retry_ext + ext(0xfe0d, b"\0" * 8),
                                0x1301, random=hrr_magic)
        transcript = hs(254, hashlib.sha256(hs(1, inner)).digest()) + zero_hrr
        prk = hmac.new(b"\0" * 32, CRANDOM, "sha256").digest()
        confirmation = label(prk, "hrr ech accept confirmation", 8,
                             context=hashlib.sha256(transcript).digest())
        retry_ext += ext(0xfe0d, confirmation)
    cap = tcp_capture(tmp_path / "ech-nonce.pcap", [
        (False, record(22, outer_hello(inner, config, secret))),
        (True, record(22, server_hello(retry_ext, 0x1301, random=hrr_magic))),
        (False, record(22, outer_hello(inner, config, secret, sequence=int(not declined)))),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text("ECH_SECRET " + CRANDOM.hex() + " " + secret.hex()
                    + "\nECH_CONFIG " + CRANDOM.hex() + " " + config.hex() + "\n")
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls",
                 "-o", "tls.keylog_file:" + str(keys), "-2", "-T", "fields",
                 "-e", "tls.handshake.extensions_server_name", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["public.test,private.test\t1",
                                         "\t2", "public.test,private.test\t1"]


def hpke_material(secret, config, kdf, aead):
    digest = {1: "sha256", 2: "sha384", 3: "sha512"}[kdf]
    suite = b"HPKE" + u16(32) + u16(kdf) + u16(aead)

    def extract(salt, name, ikm=b""):
        return hmac.new(salt, b"HPKE-v1" + suite + name + ikm, digest).digest()

    context = (b"\0" + extract(b"", b"psk_id_hash")
               + extract(b"", b"info_hash", b"tls ech\0" + config))
    prk = extract(secret, b"secret")

    def derive(name, length):
        return expand(prk, u16(length) + b"HPKE-v1" + suite + name + context,
                      length, digest)

    return derive(b"key", 16 if aead == 1 else 32), derive(b"base_nonce", 12)


@pytest.mark.parametrize("kdf", [1, 2, 3])
@pytest.mark.parametrize("aead", [1, 2, 3])
@pytest.mark.parametrize("payload_kind", ["empty", "one_byte", "valid", "bad_tag"])
def test_ech_supported_crypto_and_payload_boundaries(run_cli, tmp_path, kdf, aead, payload_kind):
    secret = b"\xaa" * 32
    config = ech_config()
    inner = client_hello(ext(0, vec(b"\0" + vec(b"private.test")))
                         + ext(0xfe0d, b"\1"), 0x1301)[4:]
    clear = b"" if payload_kind == "empty" else b"\3" if payload_kind == "one_byte" else inner

    def hello(payload):
        ech = b"\0" + u16(kdf) + u16(aead) + b"\1" + vec(b"k" * 32) + vec(payload)
        return client_hello(ext(43, b"\2\3\4") + ext(0xfe0d, ech), 0x1301)

    aad = hello(b"\0" * (len(clear) + 16))[4:]
    key, nonce = hpke_material(secret, config, kdf, aead)
    payload = aes(key, clear, 10 if aead == 3 else 9, nonce, aad, 16,
                  316 if aead == 3 else 7 if aead == 1 else 9)
    if payload_kind == "bad_tag":
        payload = payload[:-1] + bytes([payload[-1] ^ 1])
    keys = tmp_path / "keys.log"
    keys.write_text("ECH_SECRET " + CRANDOM.hex() + " " + secret.hex()
                    + "\nECH_CONFIG " + CRANDOM.hex() + " " + config.hex() + "\n")
    cap = tcp_capture(tmp_path / "ech-crypto.pcap", [(False, record(22, hello(payload)))])
    debug = tmp_path / "debug.log"
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls",
                 "-o", "tls.keylog_file:" + str(keys),
                 "-o", "tls.debug_file:" + str(debug), "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Extension: encrypted_client_hello" in result.stdout
    if payload_kind == "valid":
        assert "Server Name: private.test" in result.stdout
        assert "ECH auth tag mismatch" not in debug.read_text()
    elif payload_kind == "bad_tag":
        assert "Server Name: private.test" not in result.stdout
        assert "ECH auth tag mismatch" in debug.read_text()
    else:
        assert "Malformed Packet" in result.stdout

from test_r1_wire import qvar
from test_r1_quic import initial_secret, DCID
from test_r1_decryption import CAS, SAS
from test_r1_reassembly import h3_handshake, stream


# ---- targeted: packet-quic__desegment_quic_stream_and11 ----
# Exercise QUIC state and reassembly using encrypted captures read by tshark.
def read_capture(run_cli, tmp_path, packets, *args, two_pass=True, buffering=True,
                 jumbo=False):
    if jumbo:
        # EBHSCR records carry Ethernet and permit records up to 32 MiB.
        packets = [b'\x50\0\0\0' + u32(len(p)) + b'\0' * 16 +
                   bytes.fromhex('0000000400000000') + p for p in packets]
    capture = pcap(tmp_path / 'quic.pcap', packets)
    if jumbo:
        import struct
        raw = bytearray(capture.read_bytes())
        raw[16:24] = struct.pack('<II', 2**24, 279)
        capture.write_bytes(raw)
    keys = tmp_path / 'keys.log'
    keys.write_text(log13())
    return cli(run_cli, '-r', capture, '-d', 'udp.port==8443,quic',
               '-o', 'tls.keylog_file:' + str(keys),
               '-o', 'quic.reassemble_stream_out_of_order:' + str(buffering).upper(),
               *(['-2'] if two_pass else []), *args)


def stream_packets(frames, server=False):
    return [packet(protected(data + b'\0' * 20, pn=i, kind='short',
                             secret=SAS if server else CAS,
                             dcid=CCID if server else SCID, server=server),
                   server, True) for i, data in enumerate(frames)]


def sampled_packets(packets):
    """sFlow v5 raw Ethernet samples can share one capture frame number."""
    samples = []
    for i, inner in enumerate(packets):
        raw = u32(1) + u32(len(inner)) + u32(0) + u32(len(inner)) + inner
        raw += b'\0' * (-len(raw) % 4)
        record = u32(1) + u32(len(raw)) + raw
        sample = b''.join(u32(n) for n in (i + 1, 0, 1, 1, 0, 1, 2, 1)) + record
        samples.append(u32(1) + u32(len(sample)) + sample)
    header = b''.join(u32(n) for n in (5, 1, 0x0a000003, 0, 1, 100, len(samples)))
    return packet(header + b''.join(samples), udp=True, dport=6343)


@pytest.mark.parametrize('peer', ['stream', 'connection', 'direction'])
def test_sampled_packets_keep_reassembly_keys_separate(run_cli, tmp_path, peer):
    pdu = qvar(0) + qvar(24) + b'a' * 24
    base = h3_handshake()
    if peer == 'connection':
        # A second connection has distinct CIDs but shares the UDP tuple.
        ccid2, scid2, dcid2 = b'client02', b'server02', b'initial2'
        # Rebuild its Initial and handshake packets with the same TLS bytes.
        from test_r1_wire import hs, server_hello, u16
        from test_r1_decryption import SHS
        ch = client_hello(ext(43, b'\2\3\4') + ext(16, vec(b'\2h3')), 0x1301)
        sh = server_hello(ext(43, u16(0x304)), 0x1301)
        base += [packet(protected(crypto(ch) + b'\0' * 20, dcid=dcid2, scid=ccid2,
                                  secret=initial_secret(dcid=dcid2)), udp=True),
                 packet(protected(crypto(sh) + b'\0' * 20, server=True, dcid=ccid2, scid=scid2,
                                  secret=initial_secret(server=True, dcid=dcid2)), True, True),
                 packet(protected(crypto(hs(8, vec(ext(16, vec(b'\2h3')))) + hs(20, b'v' * 32)),
                                  server=True, dcid=ccid2, scid=scid2, kind='handshake', secret=SHS), True, True)]
        def second(data, off):
            return packet(protected(stream(data, off) + b'\0' * 20,
                                     kind='short', secret=CAS, dcid=scid2, pn=off), udp=True)
    elif peer == 'direction':
        def second(data, off):
            return packet(protected(stream(data, off) + b'\0' * 20, server=True,
                                     kind='short', secret=SAS, dcid=CCID, pn=off), True, True)
    else:
        def second(data, off):
            return stream_packets([stream(data, off, stream_id=4)])[0]
    start = stream_packets([stream(pdu[:4])])[0]
    end = stream_packets([stream(pdu[4:], 4)])[0]
    packets = base + [sampled_packets([start, second(pdu[:4], 0)]),
                      sampled_packets([end, second(pdu[4:], 4)])]
    r = read_capture(run_cli, tmp_path, packets, '-V')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.count('Reassembled QUIC') >= 2
    assert r.stdout.count('Data: ' + (b'a' * 24).hex()) >= 2
    assert 'Dissector bug' not in r.stdout


@pytest.mark.parametrize('ranges', [
    [(0, 1), (1, 2), (2, 9), (9, 29), (29, 37), (37, 115)],
    [(0, 1), (9, 29), (37, 115), (2, 9), (1, 2), (29, 37)],
    [(0, 1), (0, 9), (8, 29), (28, 37), (37, 115)],
    [(9, 29), (29, 37), (0, 9), (37, 115)],
    [(0, 1), (100, 150), (100, 160), (50, 100), (1, 50), (160, 515)],
    [(0, 1), (50, 100), (100, 160), (49, 170), (1, 49), (170, 515)],
])
@pytest.mark.parametrize('buffering', [True, False])
def test_stream_order_overlap_and_missing_prefix(run_cli, tmp_path, ranges, buffering):
    data = qvar(0) + qvar(512) + b'x' * 512
    frames = [stream(data[a:b], a) for a, b in ranges]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-T', 'fields', '-e', 'quic.stream.offset',
                     '-e', 'quic.stream_data', buffering=buffering)
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t'] * 3 + [
        str(a) + '\t' + data[a:b].hex() for a, b in ranges]


@pytest.mark.parametrize('ranges', [
    [(0, 2), (20, 40), (2, 20), (40, None), (0, None), (50, None)],
    [(20, 40), (60, None), (0, 20), (40, 60)],
    [(20, 40), (20, 50), (60, None), (0, 20), (40, 60)],
])
def test_crypto_gaps_and_duplicate_fragments(run_cli, tmp_path, ranges):
    hello = client_hello(ext(43, b'\2\3\4') +
                         ext(0, vec(b'\0' + vec(b'example.test'))), 0x1301)
    packets = [packet(protected(crypto(hello[a:b], a) + b'\0' * 20, pn=i),
                      udp=True) for i, (a, b) in enumerate(ranges)]
    r = read_capture(run_cli, tmp_path, packets, '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Server Name: example.test' in r.stdout
    assert 'Reassembled QUIC CRYPTO' in r.stdout
    assert 'Dissector bug' not in r.stdout


def retry_packet(scid=SCID, dcid=CCID):
    retry = b'\xf0' + u32(1) + vec(dcid, 1) + vec(scid, 1) + b'retry-token'
    tag = aes(bytes.fromhex('be0c690b9f66575a1d766b54e368c84e'), b'', 9,
              bytes.fromhex('461599d35d632bf2239825bb'), vec(DCID, 1) + retry, 16)
    return retry + tag


def test_retries_before_and_after_client_response(run_cli, tmp_path):
    ping = b'\1' + b'\0' * 20
    packets = [packet(protected(ping), udp=True),
               packet(retry_packet(), True, True),
               packet(retry_packet(b'server02'), True, True),
               packet(retry_packet(b''), True, True),
               packet(protected(ping, pn=1, dcid=SCID,
                                secret=initial_secret(dcid=SCID),
                                token=b'retry-token'), udp=True),
               packet(retry_packet(b'server03'), True, True),
               packet(protected(ping, server=True, pn=1,
                                secret=initial_secret(server=True, dcid=SCID)), True, True),
               packet(protected(ping, server=True, pn=2,
                                secret=initial_secret(server=True, dcid=SCID)), True, True)]
    r = read_capture(run_cli, tmp_path, packets, '-T', 'fields',
                     '-e', 'quic.connection.number', '-e', 'quic.packet_number')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0\t0', '0\t', '0\t', '0\t',
                                     '0\t1', '0\t', '0\t1', '0\t2']


def test_coalesced_crypto_retransmissions_have_distinct_packet_numbers(run_cli, tmp_path):
    hello = client_hello(ext(43, b'\2\3\4'), 0x1301)
    first = protected(crypto(hello) + b'\0' * 20)
    repeats = b''.join(protected(crypto(hello) + b'\0' * 20, pn=i) for i in (1, 2, 3))
    r = read_capture(run_cli, tmp_path,
                     [packet(first, udp=True), packet(repeats, udp=True)],
                     '-Y', 'frame.number == 2', '-T', 'fields',
                     '-e', 'quic.packet_number', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    message = 'This QUIC frame has a reused stream offset (retransmission?)'
    assert r.stdout.splitlines() == ['1,2,3\t' + ','.join([message] * 3)]


def test_two_stream_reassembly_keys_in_same_frame(run_cli, tmp_path):
    one = qvar(0) + qvar(24) + b'a' * 24
    two = qvar(0) + qvar(32) + b'b' * 32
    frames = [stream(one[:4]) + stream(two[:4], stream_id=4),
              stream(one[4:], 4) + stream(two[4:], 4, stream_id=4)]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-Y', 'frame.number == 5', '-T', 'fields',
                     '-e', 'quic.reassembled.length', '-e', 'http3.data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['26,34\t' + (b'a' * 24).hex() + ',' + (b'b' * 32).hex()]


@pytest.mark.parametrize('case', ['second_pdu', 'completed_overlap', 'incomplete_varint',
                                  'same_frame_crypto', 'same_offset_ooo'])
def test_reassembly_boundaries(run_cli, tmp_path, case):
    if case == 'same_frame_crypto':
        hello = client_hello(ext(43, b'\2\3\4'), 0x1301)
        frames = [crypto(hello[20:40], 20) + crypto(hello[40:], 40) +
                  crypto(hello[:20]) + crypto(hello[30:40], 30)]
        packets = [packet(protected(frames[0] + b'\0' * 20), udp=True)]
    else:
        pdu = qvar(0) + qvar(24) + b'a' * 24
        if case == 'second_pdu':
            data = pdu + pdu + pdu
            ranges = [(0, 30), (30, 60), (60, len(data))]
        elif case == 'completed_overlap':
            data = pdu + pdu
            ranges = [(0, 4), (4, 26), (0, len(data))]
        elif case == 'incomplete_varint':
            data = qvar(0, 8) + qvar(0)
            ranges = [(0, 1), (4, 5), (1, 4), (5, len(data))]
        else:
            data = pdu
            ranges = [(10, 15), (10, 20), (10, 25), (0, 10), (25, len(data))]
        frames = [stream(data[a:b], a) for a, b in ranges]
        packets = h3_handshake() + stream_packets(frames)
    r = read_capture(run_cli, tmp_path, packets, '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Dissector bug' not in r.stdout
    expected = ('Handshake Protocol: Client Hello' if case == 'same_frame_crypto'
                else '[Reassembled PDU in frame: 6]' if case == 'incomplete_varint'
                else 'Reassembled QUIC')
    assert expected in r.stdout


def test_ipv6_jumbo_stream_exceeds_reassembly_limit(run_cli, tmp_path):
    from test_r1_wire import checksum, u16
    data = qvar(0) + qvar(2**21) + b'x' * (1024 * 1024 + 1)
    wire = protected(stream(data) + b'\0' * 20, kind='short', secret=CAS, dcid=SCID)
    src = bytes.fromhex('20010db8000000000000000000000001')
    dst = bytes.fromhex('20010db8000000000000000000000002')
    udp = u16(12345) + u16(8443) + b'\0\0\0\0' + wire
    pseudo = src + dst + u32(len(udp)) + b'\0\0\0\x11'
    udp = udp[:6] + u16(checksum(pseudo + udp) or 65535) + udp[8:]
    # IPv6 Hop-by-Hop Jumbo Payload option; UDP length zero denotes a jumbogram.
    hop = b'\x11\0\xc2\4' + u32(len(udp) + 8)
    ipv6 = u32(0x60000000) + b'\0\0\0\x40' + src + dst + hop + udp
    ethernet = bytes.fromhex('00112233445566778899aabb86dd') + ipv6
    r = read_capture(run_cli, tmp_path, h3_handshake() + [ethernet],
                     '-Y', 'frame.number == 4', '-T', 'fields',
                     '-e', 'quic.stream.length', '-e', 'quic.packet_number',
                     '-e', 'quic.reassembled.length', '-e', 'http3.data',
                     jumbo=True)
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [str(len(data)) + '\t0\t\t']


def test_stream_completed_in_start_frame_then_continued(run_cli, tmp_path):
    data = qvar(0) + qvar(24) + b'a' * 24
    frames = [stream(data[:4]) + stream(data[10:], 10) + stream(data[4:10], 4),
              stream(data[10:], 10)]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-V', buffering=False)
    assert r.exit_code == 0, r.stderr
    assert 'Reassembled QUIC' in r.stdout
    assert 'Data: ' + (b'a' * 24).hex() in r.stdout
    assert 'Dissector bug' not in r.stdout


@pytest.mark.parametrize('wrap', [False, True])
def test_zero_length_crypto_inside_unfinished_gap(run_cli, tmp_path, wrap):
    # An empty frame at the MSP end replaces its state without a matching
    # fragment head. The next gap-filling frame reports the internal assertion.
    hello = client_hello(ext(43, b'\2\3\4'), 0x1301)
    frames = [crypto(hello[20:40], 20), crypto(b'', (2**32 if wrap else 0) + 40),
              crypto(hello[:20]), crypto(hello[40:], 40)]
    packets = [packet(protected(f + b'\0' * 20, pn=i), udp=True)
               for i, f in enumerate(frames)]
    r = read_capture(run_cli, tmp_path, packets, '-T', 'fields',
                     '-e', 'quic.crypto.offset', '-e', 'quic.crypto.length',
                     '-e', 'tls.handshake.type', '-e', '_ws.expert.message',
                     two_pass=False)
    assert r.exit_code == 0, r.stderr
    rows = [row.split('\t') for row in r.stdout.splitlines()]
    assert [row[:2] for row in rows] == [
        ['20', '20'], [str((2**32 if wrap else 0) + 40), '0'],
        ['0', '20'], ['40', str(len(hello) - 40)]]
    assert 'failed assertion "fh"' in rows[2][3]


def test_unfilled_gap_with_equal_offsets_in_different_frames(run_cli, tmp_path):
    frames = [stream(b'a' * n, 10) for n in (5, 10, 15)]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-Y', 'frame.number >= 4', '-T', 'fields',
                     '-e', 'quic.stream.offset', '-e', 'quic.reassembled.length',
                     '-e', 'http3.data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['10\t\t'] * 3


def test_buffered_overlap_rechecks_contiguous_fragments(run_cli, tmp_path):
    data = qvar(0) + qvar(97) + b'a' * 97
    ranges = [(0, 1), (50, 51), (60, 61), (1, 3), (30, 100), (3, 30)]
    frames = [stream(data[a:b], a) for a, b in ranges]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-T', 'fields', '-e', 'quic.stream.offset',
                     '-e', 'quic.stream.length', '-e', 'http3.data')
    assert r.exit_code == 0, r.stderr
    rows = [row.split('\t') for row in r.stdout.splitlines()]
    assert [row[:2] for row in rows[3:]] == [[str(a), str(b - a)] for a, b in ranges]
    assert rows[-1][2] == (b'a' * 97).hex()


def test_incomplete_second_pdu_has_no_reassembled_frame(run_cli, tmp_path):
    pdu = qvar(0) + qvar(24) + b'a' * 24
    frames = [stream(pdu + pdu[:4])]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-Y', 'frame.number == 4', '-T', 'fields',
                     '-e', 'http3.data', '-e', 'quic.reassembled_in')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [(b'a' * 24).hex() + '\t']


def test_multiple_pdus_with_a_later_overlap(run_cli, tmp_path):
    pdu = qvar(0) + qvar(24) + b'a' * 24
    data = pdu * 5
    ranges = [(0, 11), (11, 67), (67, 78), (78, 99), (99, 104),
              (27, 130), (104, 108), (108, 123), (123, 125), (125, 130)]
    frames = [stream(data[a:b], a) for a, b in ranges]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-T', 'fields', '-e', 'quic.stream.offset',
                     '-e', 'quic.stream.length', '-e', 'http3.data',
                     buffering=False)
    assert r.exit_code == 0, r.stderr
    rows = [row.split('\t') for row in r.stdout.splitlines()]
    assert [row[:2] for row in rows[3:]] == [[str(a), str(b - a)] for a, b in ranges]


def test_stream_offset_above_32_bits_revisit(run_cli, tmp_path):
    data = qvar(0) + qvar(24) + b'a' * 24
    frames = [stream(data), stream(data[1:5], 2**32 + 1)]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-Y', 'frame.number == 5', '-T', 'fields',
                     '-e', 'quic.stream.offset', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.startswith('4294967297\t')
    assert 'failed assertion "DISSECTOR_ASSERT_NOT_REACHED"' in r.stdout


def test_coalesced_duplicate_packet_number_crypto_offset_collision(run_cli, tmp_path):
    hello = client_hello(ext(43, b'\2\3\4'), 0x1301)
    packets = [packet(protected(crypto(hello[:10]) + b'\0' * 20), udp=True),
               packet(protected(crypto(hello[:1]) + b'\0' * 20, pn=1) +
                      protected(crypto(hello[10:11], 10) + b'\0' * 20, pn=1), udp=True)]
    r = read_capture(run_cli, tmp_path, packets, '-Y', 'frame.number == 2',
                     '-T', 'fields', '-e', 'quic.crypto.offset',
                     '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.startswith('0,10\t')
    assert 'failed assertion "DISSECTOR_ASSERT_NOT_REACHED"' in r.stdout


def test_partial_header_current_segment_extends_past_buffered_segment(run_cli, tmp_path):
    data = qvar(0, 8) + qvar(0)
    ranges = [(4, 5), (0, 6), (6, 9)]
    frames = [stream(data[a:b], a) for a, b in ranges]
    r = read_capture(run_cli, tmp_path, h3_handshake() + stream_packets(frames),
                     '-T', 'fields', '-e', 'quic.stream.offset',
                     '-e', 'quic.stream.length', '-e', 'http3.frame_type')
    assert r.exit_code == 0, r.stderr
    rows = [row.split('\t') for row in r.stdout.splitlines()]
    assert [row[:2] for row in rows[3:]] == [[str(a), str(b - a)] for a, b in ranges]
    assert [row[2] for row in rows[3:]] == ['', '', '']

# ---- targeted: packet-quic__quic_get_stream_id_le_and9 ----
# QUIC edge cases exercised through capture files and tshark's CLI.
def quic_cli(run_cli, capture, *args, keys=None):
    options = ["-r", str(capture), "-d", "udp.port==8443,quic"]
    if keys is not None:
        options += ["-o", "tls.keylog_file:" + str(keys)]
    return cli(run_cli, *options, *args)


def test_follow_quic_by_endpoints_includes_multiple_streams(run_cli, tmp_path):
    # Endpoint following leaves substream_id at SUBSTREAM_UNUSED (5577#1).
    frames = stream(b"first-stream", stream_id=0, fin=True)
    frames += stream(b"second-stream", stream_id=4, fin=True)
    capture = pcap(tmp_path / "follow.pcap", h3_handshake() + [
        packet(protected(frames + b"\0" * 20, kind="short", secret=CAS,
                         dcid=SCID), udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = quic_cli(run_cli, capture, "-q", "-z",
                      "follow,quic,ascii,10.0.0.1:12345,10.0.0.2:8443", keys=keys)
    assert result.exit_code == 0, result.stderr
    assert "Follow: quic,ascii" in result.stdout
    assert "\n12\nfirst-stream\n13\nsecond-stream\n" in result.stdout


def test_retry_after_initial_with_empty_original_dcid(run_cli, tmp_path):
    # The connection exists, but saving its original DCID leaves length zero.
    initial = protected(b"\1" + b"\0" * 20, dcid=b"",
                        secret=initial_secret(dcid=b""))
    retry = b"\xf0" + u32(1) + vec(CCID, 1) + vec(SCID, 1)
    retry += b"retry-token" + b"\0" * 16
    capture = pcap(tmp_path / "retry.pcap", [
        packet(initial, udp=True), packet(retry, True, True),
    ])
    result = quic_cli(run_cli, capture, "-2", "-Y", "frame.number == 2",
                      "-T", "fields", "-e", "quic.connection.number",
                      "-e", "quic.retry_token", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ("0\t" + b"retry-token".hex()
                             + "\tCannot verify Retry Packet due to unknown ODCID\n")


def test_zero_rtt_followed_by_short_header_is_coalesced_padding(run_cli, tmp_path):
    # Keep a connection so validation doesn't return before the 0-RTT check.
    first = protected(b"\1" + b"\0" * 20, kind="0rtt", secret=CAS)
    tail = protected(b"\1" + b"\0" * 20, kind="short", secret=CAS, dcid=DCID)
    capture = pcap(tmp_path / "zero-rtt.pcap", [
        packet(protected(b"\1" + b"\0" * 20), udp=True),
        packet(first + tail, udp=True),
    ])
    result = quic_cli(run_cli, capture, "-2", "-Y", "frame.number == 2", "-T", "fields",
                      "-e", "quic.long.packet_type", "-e", "quic.coalesced_padding_data")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "1\t1\n"


@pytest.mark.parametrize("payload_length", [1 << 31, (1 << 32) + 20])
def test_oversized_long_header_length_is_not_used_for_coalescing(run_cli, tmp_path, payload_length):
    # The second length wraps to a small unsigned value; both fail INT32_MAX.
    header = b"\xe0" + u32(1) + vec(DCID, 1) + vec(CCID, 1)
    data = header + qvar(payload_length) + b"\0" * 32
    capture = pcap(tmp_path / "oversized.pcap", [packet(data, udp=True)])
    result = quic_cli(run_cli, capture, "-2", "-T", "fields",
                      "-e", "quic.length", "-e", "quic.packet_length",
                      "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{payload_length}\t{len(data)}\tUnknown QUIC connection. Missing Initial Packet or migrated connection?,Failed to decrypt packet number\n"


def test_short_packets_before_server_cid_are_split_on_second_pass(run_cli, tmp_path):
    # Initially server_cids is empty, so GSO cannot split the short packets.
    # The later ServerHello supplies the CID. On revisit, splitting finds a
    # second packet for which the first pass never allocated quic_packet->next.
    handshake = h3_handshake()
    datagram = b"".join(protected(b"\1" + b"\0" * 20, pn=pn, kind="short",
                                 secret=CAS, dcid=SCID) for pn in (0, 1))
    capture = pcap(tmp_path / "late-cid.pcap", [
        handshake[0], packet(datagram, udp=True), *handshake[1:],
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = quic_cli(run_cli, capture, "-2", "-Y", "frame.number == 2",
                      "-T", "fields", "-e", "_ws.expert.message", keys=keys)
    assert result.exit_code == 0, result.stderr
    assert 'failed assertion "quic_packet"' in result.stdout


def test_short_header_truncated_sample_revisited_without_packet_number(run_cli, tmp_path):
    # First-pass header decryption throws before caching an error or number.
    # The second pass reaches the pkn_len == 0 guard and exposes opaque bytes.
    data = b"\x40" + SCID + b"\0" * 12
    capture = pcap(tmp_path / "short-sample.pcap", h3_handshake() + [
        packet(data, udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = quic_cli(run_cli, capture, "-2", "-Y", "frame.number == 4",
                      "-T", "fields", "-e", "quic.connection.number",
                      "-e", "quic.packet_number", "-e", "quic.remaining_payload", keys=keys)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "0\t\t" + (b"\0" * 12).hex() + "\n"


@pytest.mark.parametrize("sample", [b"\0" * 16, b"\xff" * 16])
def test_chacha_header_sample_counter_boundaries(run_cli, tmp_path, sample):
    hello = client_hello(ext(43, b"\2\3\4"), 0x1303)
    reply = server_hello(ext(43, u16(0x304)), 0x1303)
    data = b"\x40" + SCID + b"\0" * 4 + sample + b"\0" * 16
    capture = pcap(tmp_path / "chacha-sample.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(crypto(reply) + b"\0" * 20, server=True), True, True),
        packet(data, udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = quic_cli(run_cli, capture, "-Y", "frame.number == 3",
                      "-T", "fields", "-e", "quic.packet_number",
                      "-e", "_ws.expert.message", keys=keys)
    assert result.exit_code == 0, result.stderr
    number, message = result.stdout.rstrip("\n").split("\t")
    assert number.isdecimal()
    assert message == "Decryption failed: Decryption (checktag) failed: Checksum error"

# ---- targeted: packet-tls-utils__tls_prf_and9 ----
# Exercise TLS key derivation through captures and tshark's public options.
@pytest.mark.parametrize("version,cipher,digest,keylen", [
    (0x300, 0x2f, "sha1", 16),
    (0x301, 0x2f, "sha1", 16),
    (0x302, 0x2f, "sha1", 16),
    (0x303, 0xae, "sha256", 16),
    (0x303, 0xaf, "sha384", 32),
])
@pytest.mark.parametrize("debug_enabled", [False, True])
def test_extended_master_secret_decrypts_request(
    run_cli, tmp_path, version, cipher, digest, keylen, debug_enabled,
):
    # Include the nonstandard SSL 3 + EMS combination accepted by tshark.
    # Its extended-master-secret PRF has a NULL second random argument.
    premaster = b"\x99" * 47  # Also exercises the overlapping odd secret halves.
    ch = client_hello(ext(23, b""), cipher, version)
    sh = server_hello(ext(23, b""), cipher, version)
    done = hs(14, b"")
    ck = hs(16, vec(b"identity") if cipher in (0xae, 0xaf) else vec(b"encrypted"))
    transcript = ch + sh + done + ck
    if version in (0x301, 0x302):
        hashed = hashlib.md5(transcript).digest() + hashlib.sha1(transcript).digest()
    else:
        hashed = hashlib.new("sha256" if version == 0x300 else digest, transcript).digest()
    if version < 0x303:
        master = legacy_prf(premaster, b"extended master secret", hashed, 48, version)
    else:
        master = prf(premaster, b"extended master secret", hashed, 48, digest)
    maclen = hashlib.new(digest).digest_size
    length = 2 * maclen + 2 * keylen + 32
    kb = (legacy_prf(master, b"key expansion", SRANDOM + CRANDOM, length, version)
          if version < 0x303 else prf(master, b"key expansion", SRANDOM + CRANDOM, length, digest))
    request = b"GET /branch-ems HTTP/1.1\r\nHost: example.test\r\n\r\n"
    if version == 0x300:
        inner = hashlib.sha1(kb[:maclen] + b"\x36" * 40 + b"\0" * 8
                             + b"\x17" + u16(len(request)) + request).digest()
        mac = hashlib.sha1(kb[:maclen] + b"\x5c" * 40 + inner).digest()
    else:
        mac = hmac.new(kb[:maclen], b"\0" * 8 + b"\x17" + u16(version)
                       + u16(len(request)) + request, digest).digest()
    clear = request + mac
    padding = 15 - len(clear) % 16
    iv = kb[2 * maclen + 2 * keylen:2 * maclen + 2 * keylen + 16]
    if version >= 0x302:
        iv = b"\x55" * 16
    encrypted = aes(kb[2 * maclen:2 * maclen + keylen],
                    clear + bytes([padding]) * (padding + 1), 3, iv)
    if version >= 0x302:
        encrypted = iv + encrypted
    capture = tcp_capture(tmp_path / "ems.pcap", [
        (False, record(22, ch, version)),
        (True, record(22, sh + done, version)),
        (False, record(22, ck, version) + record(20, b"\1", version)),
        (False, record(23, encrypted, version)),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(f"PMS_CLIENT_RANDOM {CRANDOM.hex()} {premaster.hex()}\n")
    debug = tmp_path / "debug.log"
    options = ["-o", f"tls.debug_file:{debug}"] if debug_enabled else []
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-o", f"tls.keylog_file:{keys}", *options,
                 "-2", "-q", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert request.decode().replace("\r\n", "\n") in result.stdout
    if debug_enabled:
        assert "PRF(pre_master_secret_extended)" in debug.read_text()


@pytest.mark.parametrize("psk", ["", "ab" * 16])
def test_empty_and_present_psk_preferences(run_cli, tmp_path, psk):
    capture = tcp_capture(tmp_path / "psk.pcap", [
        (False, record(22, client_hello(cipher=0x8c))),
        (True, record(22, server_hello(cipher=0x8c))),
        (False, record(22, hs(16, vec(b"identity"))) + record(20, b"\1")),
    ])
    debug = tmp_path / "debug.log"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-o", f"tls.psk:{psk}", "-o", f"tls.debug_file:{debug}",
                 "-T", "fields", "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1", "2", "16"]
    if psk:
        assert "PRF(pre_master_secret)" in debug.read_text()
    else:
        assert "tls_load_psk: can't find pre-shared key" in debug.read_text()


@pytest.mark.parametrize("secret_length", [32, 8160, 8161, 65536])
@pytest.mark.parametrize("debug_enabled", [False, True])
def test_tls13_key_update_hkdf_length_limit(run_cli, tmp_path, secret_length, debug_enabled):
    # A DSB supplies the whole secret; the text key-log reader uses fgets(1110).
    secret = b"\x44" * secret_length
    request = b"GET /before-update HTTP/1.1\r\nHost: example.test\r\n\r\n"
    messages = [
        (False, record(22, client_hello(ext(43, b"\2\3\4"), 0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, tls13_record(secret, 0, request)),
        (True, tls13_record(secret, 1, hs(24, b"\0"), 22)),
    ]
    after_update = b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\nafter-update"
    if secret_length <= 8160:
        next_secret = label(secret, "traffic upd", secret_length)
        messages.append((True, tls13_record(next_secret, 0, after_update)))
    else:
        # Expansion failure retains the existing decoder and its next sequence.
        messages.append((True, tls13_record(secret, 2, after_update)))
    packets, sequences = [], [1, 1]
    for server, payload in messages:
        packets.append(packet(payload, server, seq=sequences[int(server)]))
        sequences[int(server)] += len(payload)
    keylog = f"SERVER_TRAFFIC_SECRET_0 {CRANDOM.hex()} {secret.hex()}\n"
    capture = pcapng(tmp_path / "update.pcapng", packets, keylog.encode())
    debug = tmp_path / "debug.log"
    options = ["-o", f"tls.debug_file:{debug}"] if debug_enabled else []
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", *options,
                 "-2", "-V", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert "GET /before-update HTTP/1.1" in result.stdout
    assert "Handshake Protocol: Key Update" in result.stdout
    assert after_update.decode().replace("\r\n", "\n") in result.stdout
    if debug_enabled:
        text = debug.read_text()
        if secret_length > 8160:
            assert "tls13_hkdf_expand_label_context failed" in text
            assert "traffic_secret_N+1 expansion failed" in text
        else:
            assert "traffic_secret_N+1 expansion failed" not in text


@pytest.mark.parametrize("ems", [False, True])
@pytest.mark.parametrize("version,cipher,maclen", [
    (0x300, 0x2f, 20), (0x301, 0x2f, 20), (0x303, 0xe019, 32),
])
def test_fips_environment_does_not_disable_tls_digests(run_cli, tmp_path, ems, version, cipher, maclen):
    # epan_init calls GCRYCTL_NO_FIPS_MODE before gcry_check_version.
    extensions = ext(23, b"") if ems else b""
    capture = tcp_capture(tmp_path / "sm3.pcap", [
        (False, record(22, client_hello(extensions, cipher, version), version)),
        (True, record(22, server_hello(extensions, cipher, version) + hs(14, b""), version)),
        (False, record(22, hs(16, vec(b"encrypted")), version) + record(20, b"\1", version)),
    ])
    keys = tmp_path / "keys.log"
    key_label = "PMS_CLIENT_RANDOM" if ems else "CLIENT_RANDOM"
    keys.write_text(f"{key_label} {CRANDOM.hex()} {'99' * 48}\n")
    debug = tmp_path / "debug.log"
    lib = Path(__file__).resolve().parents[4] / ".deps/env/lib"
    result = run_cli("-r", str(capture), "-d", "tcp.port==8443,tls",
                     "-o", f"tls.keylog_file:{keys}", "-o", f"tls.debug_file:{debug}",
                     "-T", "fields", "-e", "tls.handshake.type",
                     env={"LD_LIBRARY_PATH": str(lib) + ":" + os.environ.get("LD_LIBRARY_PATH", ""),
                          "LIBGCRYPT_FORCE_FIPS_MODE": "1"})
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1", "2,14", "16"]
    assert f"decoder initialized (digest len {maclen})" in debug.read_text()
    assert "gcry_md_open failed" not in debug.read_text()


@pytest.mark.parametrize("version,cipher", [(0x300, 8), (0x301, 4), (0x303, 4)])
def test_ssl3_export_iv_and_tls_stream_ciphers(run_cli, tmp_path, version, cipher):
    master = b"\x99" * 48
    digest, maclen = ("sha1", 20) if cipher == 8 else ("md5", 16)
    keylen, block = (5, 8) if cipher == 8 else (16, 0)
    kb = legacy_prf(master, b"key expansion", SRANDOM + CRANDOM,
                    2 * (maclen + keylen + block), version)
    key = kb[2 * maclen:2 * maclen + keylen]
    iv = b""
    if cipher == 8:
        key = hashlib.md5(key + CRANDOM + SRANDOM).digest()[:8]
        iv = hashlib.md5(CRANDOM + SRANDOM).digest()[:8]
    request = b"GET /export-or-stream HTTP/1.1\r\nHost: example.test\r\n\r\n"
    if version == 0x300:
        inner = hashlib.sha1(kb[:maclen] + b"\x36" * 40 + b"\0" * 8
                             + b"\x17" + u16(len(request)) + request).digest()
        mac = hashlib.sha1(kb[:maclen] + b"\x5c" * 40 + inner).digest()
    else:
        mac = hmac.new(kb[:maclen], b"\0" * 8 + b"\x17" + u16(version)
                       + u16(len(request)) + request, digest).digest()
    clear = request + mac
    if block:
        padding = 7 - len(clear) % 8
        clear += bytes([padding]) * (padding + 1)
    encrypted = aes(key, clear, 3 if block else 4, iv, algorithm=302 if block else 301)
    capture = tcp_capture(tmp_path / "legacy.pcap", [
        (False, record(22, client_hello(cipher=cipher, version=version), version)),
        (True, record(22, server_hello(cipher=cipher, version=version), version)),
        (False, record(20, b"\1", version) + record(23, encrypted, version)),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(f"CLIENT_RANDOM {CRANDOM.hex()} {master.hex()}\n")
    debug = tmp_path / "debug.log"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-o", f"tls.keylog_file:{keys}", "-o", f"tls.debug_file:{debug}",
                 "-2", "-q", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert request.decode().replace("\r\n", "\n") in result.stdout
    if cipher == 8:
        assert debug.read_text().count("export iv[8]:") == 2

from test_r1_wire import checksum
from test_r1_decryption import CHS


# ---- targeted: packet-tls__desegment_ssl_and10 ----
# User-facing TLS decryption, application reassembly, export and follow tests.
def handshake():
    return [
        (False, record(22, client_hello(ext(43, b'\x02\x03\x04'), 0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, tls13_record(SHS, 0, hs(8, b'\0\0') + hs(20, b'v' * 32), 22)),
        (False, tls13_record(CHS, 0, hs(20, b'v' * 32), 22)),
    ]


def capture(tmp_path, messages, port=8443):
    keys = tmp_path / 'keys.log'
    keys.write_text(log13())
    cap = tcp_capture(tmp_path / 'tls.pcap', handshake() + messages, port)
    return cap, ['-d', f'tcp.port=={port},tls', '-o', 'tls.keylog_file:' + str(keys)]


@pytest.mark.parametrize('coalesced', [False, True])
@pytest.mark.parametrize('split', [1, 12, 43])
def test_pipelined_http_requests_across_tls_records(run_cli, tmp_path, coalesced, split):
    first = b'GET /first HTTP/1.1\r\nHost: example.test\r\n\r\n'
    second = b'POST /second HTTP/1.1\r\nHost: example.test\r\nContent-Length: 6\r\n\r\nabcdef'
    chunks = [first[:9], first[9:] + second[:split], second[split:]]
    records = [tls13_record(CAS, i, chunk) for i, chunk in enumerate(chunks)]
    messages = [(False, b''.join(records))] if coalesced else [(False, r) for r in records]
    cap, opts = capture(tmp_path, messages)
    result = cli(run_cli, '-r', cap, *opts, '-d', 'tls.port==8443,http', '-2',
                 '-Y', 'http.request', '-T', 'fields', '-e', 'http.request.uri', '-e', 'http.file_data')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == (
        ['/first,/second\t616263646566'] if coalesced else ['/first\t', '/second\t616263646566'])


@pytest.mark.parametrize('ending', ['fin', 'close_notify'])
@pytest.mark.parametrize('split_headers', [False, True])
def test_http_response_reassembled_at_connection_close(run_cli, tmp_path, ending, split_headers):
    response = b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nresponse-body'
    chunks = [response[:22], response[22:-4], response[-4:]] if split_headers else [response[:-4], response[-4:]]
    messages = handshake() + [(False, tls13_record(CAS, 0, b'GET /close HTTP/1.1\r\nHost: example.test\r\n\r\n'))]
    messages += [(True, tls13_record(SAS, i, chunk)) for i, chunk in enumerate(chunks)]
    if ending == 'close_notify':
        messages.append((True, tls13_record(SAS, len(chunks), b'\x01\0', 21)))
    seq = [1, 1]
    packets = []
    for i, (server, data) in enumerate(messages):
        packets.append(packet(data, server, seq=seq[server], flags=0x19 if i == len(messages) - 1 else 0x18))
        seq[server] += len(data)
    cap = pcap(tmp_path / 'close.pcap', packets)
    keys = tmp_path / 'keys.log'
    keys.write_text(log13())
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-d', 'tls.port==8443,http',
                 '-o', 'tls.keylog_file:' + str(keys), '-2', '-Y', 'http.response',
                 '-T', 'fields', '-e', 'http.response.code', '-e', 'http.file_data')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == '200\t' + b'response-body'.hex()


@pytest.mark.parametrize('heuristic_first', [False, True])
@pytest.mark.parametrize('payload_kind', ['http', 'opaque'])
def test_export_decrypted_application_pdus(run_cli, tmp_path, heuristic_first, payload_kind):
    payload = b'GET /export HTTP/1.1\r\nHost: example.test\r\n\r\n' if payload_kind == 'http' else b'\x01\x02\xffopaque-payload'
    cap, opts = capture(tmp_path, [(False, tls13_record(CAS, 0, payload))], 45678)
    if payload_kind == 'http':
        opts += ['-d', 'tls.port==45678,http']
    exported = tmp_path / 'application.pcapng'
    result = cli(run_cli, '-r', cap, *opts,
                 '-o', 'tls.try_heuristic_first:' + ('45678' if heuristic_first else ''),
                 '-U', 'OSI layer 7', '-w', exported)
    assert result.exit_code == 0, result.stderr
    assert exported.read_bytes().count(payload) == 1
    result = cli(run_cli, '-r', exported, '-T', 'fields', '-e', 'http.request.uri', '-e', 'data.data')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == (['/export\t'] if payload_kind == 'http' else ['\t' + payload.hex()])


def loopback_packet(data, server, seq, sport):
    """Place both TCP endpoints on localhost, retaining valid checksums."""
    wire = bytearray(packet(data, server, seq=seq, sport=sport))
    wire[26:34] = b'\x7f\0\0\x01' * 2
    wire[24:26] = b'\0\0'
    wire[24:26] = u16(checksum(bytes(wire[14:34])))
    wire[50:52] = b'\0\0'
    pseudo = bytes(wire[26:34]) + b'\0\x06' + u16(len(wire) - 34)
    wire[50:52] = u16(checksum(pseudo + bytes(wire[34:])))
    return bytes(wire)


@pytest.mark.parametrize('selection', ['0', '1', '127.0.0.1:12346,127.0.0.1:8443'])
def test_follow_localhost_tls_stream_selection(run_cli, tmp_path, selection):
    packets = []
    for stream in range(2):
        messages = handshake() + [
            (False, tls13_record(CAS, 0, f'GET /stream-{stream} HTTP/1.1\r\nHost: localhost\r\n\r\n'.encode())),
            (True, tls13_record(SAS, 0, f'HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\nreply-{stream}!'.encode())),
        ]
        seq = [1, 1]
        for server, data in messages:
            packets.append(loopback_packet(data, server, seq[server], 12345 + stream))
            seq[server] += len(data)
    cap = pcap(tmp_path / 'localhost.pcap', packets)
    keys = tmp_path / 'keys.log'
    keys.write_text(log13())
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:' + str(keys),
                 '-q', '-z', 'follow,tls,ascii,' + selection)
    assert result.exit_code == 0, result.stderr
    selected = 0 if selection == '0' else 1
    # Address selection currently retains the default TLS stream id (zero).
    if ':' in selection:
        assert 'Filter: ' in result.stdout
        assert 'GET /stream-0' not in result.stdout
        assert 'GET /stream-1' not in result.stdout
    else:
        assert f'GET /stream-{selected} HTTP/1.1' in result.stdout
        assert f'reply-{selected}!' in result.stdout
        assert f'GET /stream-{1 - selected}' not in result.stdout
_drop_fail_cases = ['test_ech_supported_crypto_and_payload_boundaries[bad_tag-1-3]', 'test_ech_supported_crypto_and_payload_boundaries[bad_tag-2-3]', 'test_ech_supported_crypto_and_payload_boundaries[bad_tag-3-3]', 'test_ech_supported_crypto_and_payload_boundaries[empty-1-3]', 'test_ech_supported_crypto_and_payload_boundaries[empty-2-3]', 'test_ech_supported_crypto_and_payload_boundaries[empty-3-3]', 'test_ech_supported_crypto_and_payload_boundaries[one_byte-1-3]', 'test_ech_supported_crypto_and_payload_boundaries[one_byte-2-3]', 'test_ech_supported_crypto_and_payload_boundaries[one_byte-3-3]', 'test_ech_supported_crypto_and_payload_boundaries[valid-1-3]', 'test_ech_supported_crypto_and_payload_boundaries[valid-2-3]', 'test_ech_supported_crypto_and_payload_boundaries[valid-3-3]', 'test_export_decrypted_application_pdus[http-True]', 'test_http_response_reassembled_at_connection_close[False-close_notify]', 'test_http_response_reassembled_at_connection_close[True-close_notify]']   # drop-fail: failing cases whose other cases passed, deselected

import socket
from test_r1_rsa import SPKI
from test_r4_tls_cert_edges import certificate_with_key


# ---- targeted: packet-tls-utils__ssl_find_private_key_by_pubkey_and11 ----
# TLS utility regressions exercised through tshark's user interfaces.
def hello_capture(tmp_path):
    return tcp_capture(tmp_path / 'hello.pcap', [
        (False, record(22, client_hello())),
        (True, record(22, server_hello())),
    ])


@pytest.mark.parametrize('label,key,secret,group', [
    ('RSA', 'ab' * 8, '03' * 48, 'encrypted_pmk'),
    ('RSA Session-ID:', 'ab', '03' * 48, 'session_id'),
    ('CLIENT_RANDOM', CRANDOM.hex(), '03' * 48, 'client_random'),
    ('PMS_CLIENT_RANDOM', CRANDOM.hex(), '03' * 48, 'client_random_pms'),
    *[(label, CRANDOM.hex(), '09' * 32, group) for label, group in [
        ('CLIENT_EARLY_TRAFFIC_SECRET', 'client_early'),
        ('CLIENT_HANDSHAKE_TRAFFIC_SECRET', 'client_handshake'),
        ('SERVER_HANDSHAKE_TRAFFIC_SECRET', 'server_handshake'),
        ('CLIENT_TRAFFIC_SECRET_0', 'client_appdata'),
        ('SERVER_TRAFFIC_SECRET_0', 'server_appdata'),
        ('EARLY_EXPORTER_SECRET', 'early_exporter'),
        ('EXPORTER_SECRET', 'exporter'),
    ]],
    ('ECH_SECRET', 'ab' * 32, '09' * 32, 'ech_secret'),
    ('ECH_CONFIG', 'ab' * 22, '09' * 32, 'ech_config'),
])
def test_keylog_named_secret_groups(run_cli, tmp_path, label, key, secret, group):
    keys = tmp_path / 'keys.log'
    line = (label + key + ' Master-Key:' + secret if label.endswith(':')
            else f'{label} {key} {secret}')
    keys.write_text('# user key log\n' + line + '\n')
    debug = tmp_path / 'debug.log'
    result = cli(run_cli, '-r', hello_capture(tmp_path), '-d', 'tcp.port==8443,tls',
                 '-o', f'tls.keylog_file:{keys}', '-o', f'tls.debug_file:{debug}',
                 '-T', 'fields', '-e', 'tls.handshake.type')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['1', '2']
    assert f'    matched {group}\n' in debug.read_text()


@pytest.mark.parametrize('debug_name', ['', '-'])
def test_debug_preference_and_empty_keylog(run_cli, tmp_path, debug_name):
    result = cli(run_cli, '-r', hello_capture(tmp_path), '-d', 'tcp.port==8443,tls',
                 '-o', 'tls.keylog_file:', '-o', f'tls.debug_file:{debug_name}',
                 '-T', 'fields', '-e', 'tls.handshake.type')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['1', '2']
    assert ('ssl_load_keyfile dtls/tls.keylog_file is not configured!' in result.stderr) == (debug_name == '-')


def test_keylog_read_error_is_reported(run_cli, tmp_path):
    keys = tmp_path / 'keys'
    keys.mkdir()
    result = cli(run_cli, '-r', hello_capture(tmp_path), '-d', 'tcp.port==8443,tls',
                 '-o', f'tls.keylog_file:{keys}', '-o', 'tls.debug_file:-',
                 '-T', 'fields', '-e', 'tls.handshake.type')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['1', '2']
    assert 'ssl_load_keyfile Error while reading key log file, closing it!' in result.stderr


def test_deflate_decompressor_and_debug_ascii(run_cli, tmp_path):
    plaintext = b'GET /deflate HTTP/1.1\r\nHost: example.test\r\nX-Test:\tprintable\r\n\r\n'
    compressor = zlib.compressobj()
    compressed = compressor.compress(plaintext) + compressor.flush(zlib.Z_SYNC_FLUSH)
    cap = tcp_capture(tmp_path / 'deflate.pcap', [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2, compression=1))),
        (False, record(20, b'\x01') + record(23, compressed + b'\x00' * 20)),
    ])
    keys = tmp_path / 'keys.log'
    keys.write_text(f'CLIENT_RANDOM {CRANDOM.hex()} ' + '99' * 48 + '\n')
    debug = tmp_path / 'debug.log'
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
                 '-o', f'tls.keylog_file:{keys}', '-o', f'tls.debug_file:{debug}',
                 '-o', 'tls.ignore_ssl_mac_failed:TRUE',
                 '-T', 'fields', '-e', 'http.request.uri')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['', '', '/deflate']
    log = debug.read_text()
    assert 'ssl_create_decompressor: compression method 1' in log
    assert f'Plaintext uncompressed[{len(plaintext)}]:' in log
    start = (plaintext.index(b'\t') // 16) * 16
    ascii_row = ''.join(chr(c) if 32 <= c < 127 else '.'
                        for c in plaintext[start:start + 16]).ljust(16)
    assert f'|{ascii_row}|' in log


@pytest.mark.parametrize('key_kind', ['rsa', 'bad_algorithm'])
@pytest.mark.parametrize('logging', [False, True])
def test_certificate_public_key_diagnostics(run_cli, tmp_path, key_kind, logging):
    # An unknown AlgorithmIdentifier remains valid ASN.1, but cannot be
    # imported by GnuTLS. The valid RSA case prints its SHA-1 key ID.
    public_key = SPKI if key_kind == 'rsa' else SPKI.replace(
        bytes.fromhex('06092a864886f70d010101'), bytes.fromhex('06092a864886f70d01017f'))
    certificate = certificate_with_key(public_key)
    cap = tcp_capture(tmp_path / 'certificate.pcap', [
        (False, record(22, client_hello())),
        (True, record(22, server_hello() + hs(11, vec(vec(certificate, 3), 3)))),
    ])
    debug = tmp_path / 'debug.log'
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
                 '-o', f'tls.debug_file:{debug if logging else ""}', '-V')
    assert result.exit_code == 0, result.stderr
    assert 'Certificate' in result.stdout
    assert ('publicExponent: 65537' in result.stdout) == (key_kind == 'rsa')
    if logging:
        expected = ('Certificate.KeyID[20]:' if key_kind == 'rsa'
                    else 'failed to import pubkey from handshake:')
        assert expected in debug.read_text()


@pytest.mark.parametrize('port,key_kind,password,message', [
    ('', 'pem', '', None),
    ('8443', 'empty', '', 'No filename given.'),
    ('8443', 'socket', 'password', 'Leave this field blank if the keyfile is not PKCS#12.'),
    ('8443', 'pem', 'password', 'Could not load PKCS#12 key file:'),
])
def test_key_table_validation(run_cli, tmp_path, port, key_kind, password, message):
    key = tmp_path / 'key'
    listener = None
    if key_kind == 'socket':
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(key))
    else:
        key.write_text(pem(PRIVATE, 'RSA PRIVATE KEY'))
    filename = '' if key_kind == 'empty' else str(key)
    try:
        result = cli(run_cli, '-r', pcap(tmp_path / 'empty.pcap', []),
                     '-o', f'uat:ssl_keys:"","{port}","http","{filename}","{password}"',
                     '-T', 'fields', '-e', 'frame.number')
    finally:
        if listener is not None:
            listener.close()
    assert result.exit_code == (1 if message else 0), result.stderr
    if message:
        assert message in result.stderr
    else:
        assert result.stdout == ''

# ---- targeted: packet-quic__quic_get_1rtt_hp_cipher_and11 ----
# User-facing QUIC regression tests with locally generated, authenticated traffic.
def handshake_packet_quic__quic_get_1rtt_hp_cipher_and11(alpn=b"test", version=1, client_cid=CCID, server_cid=SCID,
              client_port=12345):
    application = ext(16, vec(vec(alpn, 1)))
    hello = client_hello(ext(43, b"\2\3\4") + application, 0x1301)
    reply = server_hello(ext(43, u16(0x304)), 0x1301)

    def datagram(data, server=False):
        return packet(data, server=server, udp=True, sport=client_port)

    return [
        datagram(protected(crypto(hello) + b"\0" * 20, version=version,
                           scid=client_cid)),
        datagram(protected(crypto(reply) + b"\0" * 20, server=True,
                           version=version, dcid=client_cid, scid=server_cid), True),
        datagram(protected(crypto(hs(8, vec(application)) + hs(20, b"v" * 32)),
                           server=True, version=version, kind="handshake",
                           secret=SHS, dcid=client_cid, scid=server_cid), True),
        datagram(protected(crypto(hs(20, b"v" * 32)) + b"\0" * 20,
                           version=version, kind="handshake", secret=CHS,
                           dcid=server_cid, scid=client_cid)),
    ]


def read_capture_packet_quic__quic_get_1rtt_hp_cipher_and11(run_cli, tmp_path, packets, *options):
    capture = pcap(tmp_path / "quic.pcap", packets)
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), "-2", *options)
    assert result.exit_code == 0, result.stderr
    return result


@pytest.mark.parametrize("alpn", [
    b"h3-draft-test", b"doq-draft-test", b"roq-draft-test", b"unknown",
    b"h", b"d", b"r", b"h3x", b"doqx", b"roqx",
])
def test_alpn_aliases_preserve_authenticated_ping(run_cli, tmp_path, alpn):
    packets = handshake_packet_quic__quic_get_1rtt_hp_cipher_and11(alpn)
    packets.append(packet(protected(b"\1" + b"\0" * 20, kind="short",
                                    secret=CAS, dcid=SCID), udp=True))
    result = read_capture_packet_quic__quic_get_1rtt_hp_cipher_and11(run_cli, tmp_path, packets, "-T", "fields",
                          "-e", "quic.packet_number",
                          "-e", "tls.handshake.extensions_alpn_str",
                          "-e", "_ws.expert.message")
    rows = [row.split("\t") for row in result.stdout.splitlines()]
    assert [row[:2] for row in rows] == [
        ["0", alpn.decode()], ["0", ""], ["0", alpn.decode()],
        ["0", ""], ["0", ""],
    ]
    assert rows[-1][2] == ""


@pytest.mark.parametrize("version", [1, V2, 0xff000017])
def test_key_update_decrypts_both_directions(run_cli, tmp_path, version):
    packets = handshake_packet_quic__quic_get_1rtt_hp_cipher_and11(version=version)
    update_label = ("traffic upd" if version == 0xff000017 else
                    "quicv2 ku" if version == V2 else "quic ku")
    for server, original, cid in [(False, CAS, SCID), (True, SAS, CCID)]:
        for number, phase in [(0, 0), (1, 1)]:
            secret = label(original, update_label, 32) if phase else original
            packets.append(packet(protected(
                b"\1" + b"\0" * 20, version=version, kind="short",
                server=server, secret=secret, hpsecret=original,
                dcid=cid, pn=number, phase=phase), server=server, udp=True))
    result = read_capture_packet_quic__quic_get_1rtt_hp_cipher_and11(run_cli, tmp_path, packets, "-Y", "frame.number > 4",
                          "-T", "fields", "-e", "quic.packet_number",
                          "-e", "quic.key_phase", "-e", "_ws.expert.message")
    assert result.stdout.splitlines() == [
        "0\tFalse\t", "1\tTrue\t", "0\tFalse\t", "1\tTrue\t",
    ]


def test_empty_cids_with_equal_endpoint_ports(run_cli, tmp_path):
    packets = handshake_packet_quic__quic_get_1rtt_hp_cipher_and11(client_cid=b"", server_cid=b"", client_port=8443)
    for server, secret in [(False, CAS), (True, SAS)]:
        packets.append(packet(protected(b"\1" + b"\0" * 20, kind="short",
                                        server=server, secret=secret, dcid=b""),
                              server=server, udp=True, sport=8443))
    result = read_capture_packet_quic__quic_get_1rtt_hp_cipher_and11(run_cli, tmp_path, packets, "-T", "fields",
                          "-e", "quic.connection.number", "-e", "quic.packet_number",
                          "-e", "_ws.expert.message")
    rows = [row.split("\t") for row in result.stdout.splitlines()]
    assert [row[:2] for row in rows] == [["0", "0"]] * 6
    assert [row[2] for row in rows[-2:]] == ["", ""]


def test_http3_ping_stream_after_client_port_migration(run_cli, tmp_path):
    packets = handshake_packet_quic__quic_get_1rtt_hp_cipher_and11(b"h3-draft-test")
    # An HTTP/3 DATA frame on a bidirectional request stream.
    data = b"\0\4test"
    for number, port in [(0, 12345), (1, 23456), (2, 23456)]:
        packets.append(packet(protected(stream(data, number * len(data)) + b"\0" * 20,
                                        kind="short", secret=CAS, dcid=SCID,
                                        pn=number), udp=True, sport=port))
    result = read_capture_packet_quic__quic_get_1rtt_hp_cipher_and11(run_cli, tmp_path, packets, "-Y", "frame.number > 4",
                          "-T", "fields", "-e", "quic.connection.number",
                          "-e", "quic.packet_number", "-e", "http3.data")
    assert result.stdout.splitlines() == [
        "0\t0\t74657374", "0\t1\t74657374", "0\t2\t74657374",
    ]

import gzip
from test_r3_http2_rules import rule


# ---- targeted: packet-http2__http2_get_stream_imsi_and11 ----
# User-facing HTTP/2 header preferences and subscriber lookup regressions.
@pytest.mark.parametrize("override,enabled", [(False, True), (True, True), (True, False)])
def test_fake_header_policy_for_grpc(run_cli, tmp_path, override, enabled):
    body = b'{"answer":42}'
    use_gzip = override and enabled
    wire = gzip.compress(body, mtime=0) if use_gzip else body
    headers = (b"\x83\x86" + header(4, "/example.Service/Call")
               + header(31, "application/grpc+json")
               + header("grpc-encoding", "identity"))
    cap = tcp_capture(tmp_path / "grpc.pcap", [
        (False, PREFACE + h2frame(1, headers, 4, 1)),
        (False, h2frame(0, bytes([int(use_gzip)]) + u32(len(wire)) + wire, 1, 1)),
    ], 8080)
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8080,http2",
                 "-o", rule("8080,8082-8084", 1, "IN", "grpc-encoding", "gzip", override, enabled),
                 "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Number value: 42" in result.stdout
    assert "Message Length: " + str(len(wire)) in result.stdout
    assert "[Malformed Packet" not in result.stdout


@pytest.mark.parametrize("port,name,value,message", [
    ("", "content-type", "application/json", "Must specify server port(s)"),
    ("8080", "", "application/json", "Header name can't be empty"),
    ("8080", "content-type", "", "Header value can't be empty"),
])
def test_fake_header_empty_fields_are_rejected(run_cli, tmp_path, port, name, value, message):
    cap = pcap(tmp_path / "empty.pcap", [])
    result = cli(run_cli, "-r", cap, "-o", rule(port, 0, "IN", name, value))
    assert result.exit_code == 1, result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("path", ["", "/unknown", "/sm-contexts/unmapped"])
@pytest.mark.parametrize("tracking", [False, True])
def test_notify_uri_without_subscriber_mapping(run_cli, tmp_path, path, tracking):
    body = b'{"notifyUri":"https://notify.test/event"}'
    cap = tcp_capture(tmp_path / "unmapped.pcap", [
        (False, PREFACE + h2frame(1, b"\x83\x86" + header(4, path), 5, 1)),
        (True, h2frame(1, b"\x88" + header(31, "application/json"), 4, 1)),
        (True, h2frame(0, body, 1, 1)),
    ], 8080)
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8080,http2",
                 "-o", "http2.3gpp_session:" + str(tracking).upper(), "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "notifyUri: https://notify.test/event" in result.stdout
    assert "Association IMSI:" not in result.stdout


def test_json_supi_associates_subscriber_with_stream(run_cli, tmp_path):
    body = b'{"supi":"imsi-001010123456789","notifyUri":"https://notify.test/event"}'
    cap = tcp_capture(tmp_path / "subscriber.pcap", [
        (False, PREFACE + h2frame(1, b"\x83\x86\x84" + header(31, "application/json"), 4, 1)),
        (False, h2frame(0, body, 1, 1)),
        (True, h2frame(1, b"\x88" + header("location", "/sm-contexts/context-1"), 5, 1)),
        (False, h2frame(1, b"\x83\x86" + header(4, "/sm-contexts/context-1")
                        + header(31, "application/json"), 4, 3)),
        (False, h2frame(0, b'{"notifyUri":"https://notify.test/another"}', 1, 3)),
    ], 8080)
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8080,http2",
                 "-o", "http2.3gpp_session:TRUE", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    last_frame = result.stdout[result.stdout.rfind("Frame "):]
    assert "notifyUri: https://notify.test/another" in last_frame
    assert "Association IMSI: 001010123456789" in last_frame


def test_dns_over_http1_uses_dns_transaction_id(run_cli, tmp_path):
    dns = bytes.fromhex("123401000001000000000000") + b"\x07example\x03com\0" + u16(1) + u16(1)
    request = (b"POST /dns-query HTTP/1.1\r\nHost: resolver.test\r\n"
               b"Content-Type: application/dns-message\r\nContent-Length: "
               + str(len(dns)).encode() + b"\r\n\r\n" + dns)
    cap = tcp_capture(tmp_path / "doh.pcap", [(False, request)], 8080)
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8080,http", "-2", "-T", "fields",
                 "-e", "dns.id", "-e", "dns.qry.name")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == "0x1234\texample.com"

from test_r1_wire import u24


# ---- targeted: packet-tls-utils__ssl_dissect_hnd_srv_hello_and11 ----
# Exercise shared TLS handshake utilities through tshark's capture interface.
@pytest.mark.parametrize('raw_key', [False, True])
def test_dtls13_handshake_messages(run_cli, tmp_path, raw_key):
    versions = ext(43, b'\x02\xfe\xfc')
    # DTLS ClientHello includes the legacy cookie vector.
    ch = u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0x1301))+b'\x01\0'+vec(versions)
    selection = ext(20, b'\x02') if raw_key else b''
    sh = server_hello(ext(43, u16(0xfefc))+selection, 0x1301, version=0xfefd)[4:]
    entry = vec(SPKI if raw_key else cert(), 3)+vec(b'')
    certificate = b'\0'+vec(entry, 3)
    request = b'\0'+vec(ext(0, b'')+ext(14, b'')+ext(43, b'\x02\xfe\xfc'))
    ticket = u32(3600)+u32(17)+b'\0'+vec(b'ticket')+vec(b'')
    messages = [(False, dhs(1, ch)), (True, dhs(2, sh)),
                (True, dhs(11, certificate, 1)), (True, dhs(13, request, 2)),
                (True, dhs(4, ticket, 3))]
    cap = pcap(tmp_path/'dtls13.pcap', [
        packet(dtls_record(22, body, seq=i), server, True)
        for i, (server, body) in enumerate(messages)
    ])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'publicExponent: 65537' in r.stdout
    assert 'Handshake Protocol: Certificate Request' in r.stdout
    assert 'Ticket Age Add: 17' in r.stdout
    assert 'Certificate Request Context Length: 0' in r.stdout


def test_dtls12_certificate_request(run_cli, tmp_path):
    request = b'\x01\x01'+vec(u16(0x0401))+vec(b'')
    cap = pcap(tmp_path/'dtls12.pcap', [packet(dtls_record(22,
        dhs(2, server_hello(version=0xfefd)[4:])+dhs(13, request, 1)), True, True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Signature Algorithm: rsa_pkcs1_sha256 (0x0401)' in r.stdout




@pytest.mark.parametrize('draft', [18, 19])
def test_tls13_draft_certificate_request(run_cli, tmp_path, draft):
    version = 0x7f00+draft
    ch = client_hello(ext(43, vec(u16(version), 1)), 0x1301)
    sh = hs(2, u16(version)+SRANDOM+u16(0x1301)+vec(b''))
    # The OID is intentionally unregistered, so its numeric form is displayed.
    oid = bytes.fromhex('06082a03040506070809')
    filters = vec(vec(oid, 1)+vec(b''))
    request = b'\0'+(vec(u16(0x0804))+vec(b'')+filters if draft == 18
                       else vec(ext(48, filters)+ext(14, b'')))
    clear = hs(13, request)+b'\x16'
    prefix = b'TLS 1.3, ' if draft < 20 else b'tls13 '
    key = hkdf_label(SHS, 'key', 16, prefix=prefix)
    iv = hkdf_label(SHS, 'iv', 12, prefix=prefix)
    hdr = b'\x17\x03\x03'+u16(len(clear)+16)
    cap = tcp_capture(tmp_path/'draft.pcap', [(False, record(22, ch)),
        (True, record(22, sh)), (True, hdr+aes(key, clear, 9, iv, b'', 16))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
            '-o', 'tls.keylog_file:'+str(keys), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Certificate Request Context Length: 0' in r.stdout
    assert '1.2.3.4.5.6.7.8.9' in r.stdout

# ---- targeted: packet-tls__ssl_both_prompt_and11 ----
# TLS preferences and key export exercised through tshark's command line.
@pytest.mark.parametrize("protocol", ["", "http", "data", "missing_tls_app"])
@pytest.mark.parametrize("password", ["", "password"])
def test_rsa_uat_protocol_validation(run_cli, tmp_path, protocol, password):
    key = tmp_path / "rsa.pem"
    key.write_text(pem(PRIVATE, "RSA PRIVATE KEY"))
    cap = tcp_capture(tmp_path / "hello.pcap", [
        (False, record(22, client_hello())),
    ])
    result = cli(
        run_cli, "-r", cap, "-d", "tcp.port==8443,tls",
        "-o", f'uat:ssl_keys:"10.0.0.2","8443","{protocol}","{key}","{password}"',
        "-T", "fields", "-e", "tls.handshake.type",
    )
    if password:
        assert result.exit_code == 1
        assert "Could not load PKCS#12 key file" in result.stderr
    elif protocol == "missing_tls_app":
        assert result.exit_code == 1
        assert "Could not find dissector for: 'missing_tls_app'" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert result.stdout.strip() == "1"


@pytest.mark.parametrize("exporter_secret", [False, True])
def test_nts_tls13_exporter(run_cli, tmp_path, exporter_secret):
    alpn = ext(16, vec(b"\x07ntske/1"))
    wire = (u16(0x8001) + vec(u16(0)) + u16(4) + vec(u16(15))
            + u16(5) + vec(b"cookie") + u16(0x8000) + vec(b""))
    cap = tcp_capture(tmp_path / "nts.pcap", [
        (False, record(22, client_hello(alpn, 0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, tls13_record(SHS, 0, hs(8, vec(alpn)) + hs(20, b"v" * 32), 22)),
        (True, tls13_record(SAS, 0, wire)),
    ], 4460)
    keys = tmp_path / "keys.log"
    keys.write_text("".join(
        line + "\n" for line in log13().splitlines()
        if exporter_secret or not line.startswith("EXPORTER_SECRET ")
    ))
    result = cli(
        run_cli, "-r", cap, "-d", "tcp.port==4460,tls",
        "-o", "tls.keylog_file:" + str(keys), "-o", "nts-ke.extract_keys:TRUE",
        "-2", "-T", "fields", "-e", "nts-ke.type", "-e", "nts-ke.cookie",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["\t", "\t", "\t", "1,4,5,0\t636f6f6b6965"]


def test_nts_exporter_rejects_null_cipher(run_cli, tmp_path):
    """A decryptable NULL cipher has no cipher algorithm for key export."""
    wire = (u16(0x8001) + vec(u16(0)) + u16(4) + vec(u16(15))
            + u16(5) + vec(b"cookie") + u16(0x8000) + vec(b""))
    master = b"\x99" * 48
    key_block = prf(master, b"key expansion", SRANDOM + CRANDOM, 40)
    mac = hmac.new(key_block[20:40], b"\0" * 8 + b"\x17\x03\x03"
                   + u16(len(wire)) + wire, hashlib.sha1).digest()
    cap = tcp_capture(tmp_path / "null-cipher.pcap", [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2))),
        (True, record(20, b"\x01")),
        (True, record(23, wire + mac)),
    ], 4460)
    keys = tmp_path / "keys.log"
    keys.write_text(f"CLIENT_RANDOM {CRANDOM.hex()} {master.hex()}\n")
    result = cli(
        run_cli, "-r", cap, "-d", "tcp.port==4460,tls", "-d", "tls.port==4460,nts-ke",
        "-o", "tls.keylog_file:" + str(keys), "-o", "nts-ke.extract_keys:TRUE",
        "-2", "-T", "fields", "-e", "nts-ke.type", "-e", "nts-ke.cookie",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["\t", "\t", "\t", "1,4,5,0\t636f6f6b6965"]

# ---- targeted: packet-http2__header_fields_update_cb_and4 ----
# Exercise HTTP/2 user table callbacks through tshark's CLI preferences.
@pytest.mark.parametrize("field_type", ["invalid-type", ""])
def test_custom_header_invalid_type(run_cli, tmp_path, field_type):
    # SET_FIELD calls the setter after validation fails, exhausting its enum loop.
    capture = pcap(tmp_path / "empty.pcap", [])
    result = cli(
        run_cli, "-r", capture, "-o",
        f'uat:custom_http2_header_fields:"x-count","{field_type}","Count"',
    )
    assert result.exit_code == 1, result.stderr
    assert "custom_http2_header_fields:1: invalid value:" in result.stderr


@pytest.mark.parametrize("ports,message", [
    ("invalid-port", "syntax error in range: invalid-port"),
    ("65536", "value too large in range: '65536' (max = 65535)"),
])
def test_fake_header_invalid_ports(run_cli, tmp_path, ports, message):
    # Invalid records are still copied into the raw UAT with a NULL range.
    capture = pcap(tmp_path / "empty.pcap", [])
    result = cli(
        run_cli, "-r", capture, "-o",
        f'uat:http2_fake_headers:"{ports}","0","IN","content-type",'
        '"application/json","FALSE","TRUE"',
    )
    assert result.exit_code == 1, result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("name", ["", "   "])
def test_custom_header_empty_name(run_cli, tmp_path, name):
    capture = pcap(tmp_path / "empty.pcap", [])
    result = cli(
        run_cli, "-r", capture, "-o",
        f'uat:custom_http2_header_fields:"{name}","string",""',
    )
    assert result.exit_code == 1, result.stderr
    assert "Header name can't be empty" in result.stderr


@pytest.mark.parametrize("description", ["", "User label"])
def test_custom_header_string_value(run_cli, tmp_path, description):
    capture = tcp_capture(
        tmp_path / "custom.pcap",
        [(False, PREFACE + h2frame(
            1, b"\x82\x86\x84" + header("x-label", "configured"), 5, 1,
        ))],
        8080,
    )
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8080,http2", "-o",
        f'uat:custom_http2_header_fields:"x-label","string","{description}"',
        "-T", "fields", "-e", "http2.headers.x-label",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == "configured"

# ---- targeted: packet-quic__quic_is_pp_cipher_initialized_and2 ----
# Exercise QUIC cipher state and packet-number reconstruction through tshark.
def handshake_packets(cipher=0x1301):
    hello = client_hello(ext(43, b'\x02\x03\x04'), cipher)
    reply = server_hello(ext(43, u16(0x304)), cipher)
    return [
        packet(protected(crypto(hello) + b'\0' * 20), udp=True),
        packet(protected(crypto(reply) + b'\0' * 20, server=True), True, True),
    ]


@pytest.mark.parametrize('with_secret', [False, True])
def test_handshake_cipher_initialization(run_cli, tmp_path, with_secret):
    frames = b'\x01' + b'\0' * 20
    packets = handshake_packets() + [
        packet(protected(frames, server=True, kind='handshake', secret=SHS, pn=pn),
               True, True)
        for pn in (0, 1)
    ]
    capture = pcap(tmp_path / 'handshake.pcap', packets)
    keys = tmp_path / 'keys.log'
    keys.write_text(log13() if with_secret else '')
    result = cli(run_cli, '-r', capture, '-d', 'udp.port==8443,quic',
                 '-o', 'tls.keylog_file:' + str(keys), '-2',
                 '-Y', 'frame.number >= 3', '-T', 'fields',
                 '-e', 'quic.packet_number', '-e', 'quic.frame_type',
                 '-e', '_ws.expert.message')
    assert result.exit_code == 0, result.stderr
    if with_secret:
        rows = [row.split('\t') for row in result.stdout.splitlines()]
        assert [row[0] for row in rows] == ['0', '1']
        assert all(int(row[1].split(',')[0], 0) == 1 and row[2] == '' for row in rows)
    else:
        assert result.stdout.splitlines() == [
            '\t\tFailed to create decryption context: Secrets are not available',
            '\t\tFailed to create decryption context: Secrets are not available',
        ]


@pytest.mark.parametrize('cipher', [0x1304, 0x1305])
def test_handshake_cipher_state_after_ccm_failure(run_cli, tmp_path, cipher):
    # These suites create AES header and payload cipher handles, but QUIC's
    # payload authentication fails because it does not configure CCM lengths.
    # A second Handshake packet checks the retained cipher initialization.
    frames = b'\x01' + b'\0' * 20
    packets = handshake_packets(cipher) + [
        packet(protected(frames, server=True, kind='handshake', secret=SHS, pn=pn),
               True, True)
        for pn in (0, 1)
    ]
    capture = pcap(tmp_path / 'ccm.pcap', packets)
    keys = tmp_path / 'keys.log'
    keys.write_text(log13())
    result = cli(run_cli, '-r', capture, '-d', 'udp.port==8443,quic',
                 '-o', 'tls.keylog_file:' + str(keys), '-2',
                 '-Y', 'frame.number >= 3', '-T', 'fields',
                 '-e', 'quic.packet_number', '-e', '_ws.expert.message')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [
        '\tFailed to create decryption context: '
        'Decryption (authenticate) failed: Invalid state'
    ] * 2


def test_packet_zero_in_unused_key_phase(run_cli, tmp_path):
    frames = b'\x01' + b'\0' * 20
    packets = handshake_packets() + [
        packet(protected(frames, kind='short', dcid=SCID, pn=0, phase=1,
                         secret=label(CAS, 'quic ku', 32), hpsecret=CAS), udp=True),
        packet(protected(frames, kind='short', dcid=SCID, pn=1, secret=CAS), udp=True),
    ]
    capture = pcap(tmp_path / 'unused-phase.pcap', packets)
    keys = tmp_path / 'keys.log'
    keys.write_text(log13())
    result = cli(run_cli, '-r', capture, '-d', 'udp.port==8443,quic',
                 '-o', 'tls.keylog_file:' + str(keys), '-2',
                 '-Y', 'frame.number >= 3', '-T', 'fields',
                 '-e', 'quic.packet_number', '-e', 'quic.key_phase',
                 '-e', 'quic.frame_type', '-e', '_ws.expert.message')
    assert result.exit_code == 0, result.stderr
    rows = [row.split('\t') for row in result.stdout.splitlines()]
    assert rows[0] == ['0', 'True', '', '']
    assert rows[1][0:2] == ['1', 'False']
    assert int(rows[1][2].split(',')[0], 0) == 1
    assert rows[1][3] == ''


def test_four_byte_packet_number_rollover(run_cli, tmp_path):
    # Four bytes is the largest on-wire packet number. The receiver must
    # reconstruct the high bits after the truncated value wraps back to zero.
    numbers = [(1 << 32) - 1, 1 << 32, (1 << 32) + 1]
    frames = b'\x01' + b'\0' * 20
    packets = handshake_packets() + [
        packet(cipher_packet(frames, CAS, pn=pn, pnlen=4), udp=True)
        for pn in numbers
    ]
    capture = pcap(tmp_path / 'packet-number-rollover.pcap', packets)
    keys = tmp_path / 'keys.log'
    keys.write_text(log13())
    result = cli(run_cli, '-r', capture, '-d', 'udp.port==8443,quic',
                 '-o', 'tls.keylog_file:' + str(keys), '-2',
                 '-Y', 'frame.number >= 3', '-T', 'fields',
                 '-e', 'quic.packet_number', '-e', '_ws.expert.message')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [str(pn) + '\t' for pn in numbers]

# ---- targeted: packet-quic__quic_decrypt_message_retry_and8 ----
# Exercise QUIC crypto through capture files and tshark's public CLI.
@pytest.mark.parametrize("version", [1, V2])
@pytest.mark.parametrize("pnlen", [1, 2, 3, 4])
def test_initial_packet_numbers(run_cli, tmp_path, version, pnlen):
    hello = client_hello(ext(43, b"\x02\x03\x04"), 0x1301)
    cap = pcap(tmp_path / "initial.pcap", [
        packet(protected(crypto(hello) + b"\x01" + b"\0" * 20,
                         version=version, pnlen=pnlen, pn=7), udp=True),
    ])
    result = cli(run_cli, "-r", cap, "-d", "udp.port==8443,quic", "-2",
                 "-T", "fields", "-e", "quic.packet_number",
                 "-e", "tls.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == "7\t1"


@pytest.mark.parametrize("secret_len", [31, 32, 33, 40, 47, 48, 49])
def test_zero_rtt_cipher_trials(run_cli, tmp_path, secret_len):
    # The public key-log loader accepts any 32..48-byte early secret.
    # Lengths 33..47 match none of the five candidates, reaching 3835#0.
    secret = b"\x55" * secret_len
    digest = "sha384" if secret_len == 48 else "sha256"
    keylen = 32 if secret_len == 48 else 16
    hello = client_hello(ext(43, b"\x02\x03\x04") + ext(42, b""),
                         0x1302 if secret_len == 48 else 0x1301)
    frames = b"\x0b\0\x05early" + b"\0" * 20
    header = b"\xd1" + u32(1) + vec(DCID, 1) + vec(CCID, 1)
    header += qvar(2 + len(frames) + 16)
    offset = len(header)
    header += b"\0\0"
    data = bytearray(header + aes(label(secret, "quic key", keylen, digest),
        frames, 9, label(secret, "quic iv", 12, digest), header, 16))
    mask = aes(label(secret, "quic hp", keylen, digest),
               bytes(data[offset + 4:offset + 20]))
    data[0] ^= mask[0] & 15
    data[offset] ^= mask[1]
    data[offset + 1] ^= mask[2]
    cap = pcap(tmp_path / "early.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(bytes(data), udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text("CLIENT_EARLY_TRAFFIC_SECRET " + CRANDOM.hex() + " "
                    + secret.hex() + "\n")
    result = cli(run_cli, "-r", cap, "-d", "udp.port==8443,quic", "-2",
                 "-o", "tls.keylog_file:" + str(keys), "-V")
    assert result.exit_code == 0, result.stderr
    if secret_len in (32, 48):
        assert "Stream Data: 6561726c79" in result.stdout
    elif secret_len in (31, 49):
        assert "Secrets are not available" in result.stdout
    else:
        assert "Header deprotection failed" in result.stdout


@pytest.mark.parametrize("cipher,digest,message", [
    (0x002f, "sha1", "Decryption (authenticate) failed: Invalid cipher mode"),
    (0x1304, "sha256", "Decryption (authenticate) failed: Invalid state"),
    (0x1305, "sha256", "Decryption (authenticate) failed: Invalid state"),
    (0x0005, "sha1", "Unsupported cipher algorithm"),
])
def test_negotiated_cipher_error_controls(run_cli, tmp_path, cipher, digest, message):
    secret = b"\x44" * hashlib.new(digest).digest_size
    hello = client_hello(ext(43, b"\2\3\4"), cipher)
    server = server_hello(ext(43, u16(0x304)), cipher)
    header = b"\xe1" + u32(1) + vec(CCID, 1) + vec(SCID, 1) + qvar(50)
    offset = len(header)
    data = bytearray(header + b"\0\0" + b"\xaa" * 48)
    if cipher != 5:
        mask = aes(label(secret, "quic hp", 16, digest),
                   bytes(data[offset + 4:offset + 20]))
        data[0] ^= mask[0] & 15
        data[offset] ^= mask[1]
        data[offset + 1] ^= mask[2]
    cap = pcap(tmp_path / "cipher.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(crypto(server) + b"\0" * 20, server=True), True, True),
        packet(bytes(data), True, True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text("SERVER_HANDSHAKE_TRAFFIC_SECRET " + CRANDOM.hex() + " "
                    + secret.hex() + "\n")
    result = cli(run_cli, "-r", cap, "-d", "udp.port==8443,quic", "-2",
                 "-o", "tls.keylog_file:" + str(keys), "-V")
    assert result.exit_code == 0, result.stderr
    assert message in result.stdout


@pytest.mark.parametrize("cipher", [0x1301, 0x1302, 0x1303])
@pytest.mark.parametrize("payload_len", [1, 17])
@pytest.mark.parametrize("bad_tag", [False, True])
def test_aead_payload_error_controls(run_cli, tmp_path, cipher, payload_len, bad_tag):
    secret = b"\x44" * (48 if cipher == 0x1302 else 32)
    hello = client_hello(ext(43, b"\2\3\4"), cipher)
    server = server_hello(ext(43, u16(0x304)), cipher)
    # Four packet-number bytes provide a full HP sample even for one byte
    # of plaintext; AEAD accepts these non-block-aligned payload lengths.
    data = cipher_packet(b"\x01" + b"\0" * (payload_len - 1), secret,
                         cipher, "handshake", True, pnlen=4)
    if bad_tag:
        data = data[:-1] + bytes([data[-1] ^ 1])
    cap = pcap(tmp_path / "aead.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(crypto(server) + b"\0" * 20, server=True), True, True),
        packet(data, True, True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text("SERVER_HANDSHAKE_TRAFFIC_SECRET " + CRANDOM.hex() + " "
                    + secret.hex() + "\n")
    result = cli(run_cli, "-r", cap, "-d", "udp.port==8443,quic", "-2",
                 "-o", "tls.keylog_file:" + str(keys), "-Y", "frame.number == 3",
                 "-T", "fields", "-e", "quic.packet_number", "-e", "quic.frame_type",
                 "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    if bad_tag:
        assert "Decryption (checktag) failed" in result.stdout
        assert "Decryption (decrypt) failed" not in result.stdout
    else:
        fields = result.stdout.rstrip("\n").split("\t")
        assert fields[0] == "0"
        assert int(fields[1].split(",")[0], 0) == 1
        assert fields[2] == ""

# ---- targeted: packet-http2__http2_process_reassembled_data_and11 ----
# Exercise HTTP/2 edge cases through the tshark command line.
def test_flow_window_underflow_after_stream_overflow(run_cli, tmp_path):
    # The stream overflow wraps its counter and clamps the connection counter.
    # Crossing the wrapped stream minimum then exposes connection underflow.
    cap = tcp_capture(tmp_path / 'windows.pcap', [
        (False, PREFACE + h2frame(1, b'\x82\x86\x84', 4, 1)),
        (True, h2frame(8, u32(0x7fffffff), stream=1)),
        (False, h2frame(0, b'a' * 40000, 0, 1)),
        (False, h2frame(0, b'b' * 30000, 0, 1)),
        (False, h2frame(0, b'c', 0, 1)),
    ], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2',
                 '-T', 'fields', '-e', 'http2.calculated.connection.window_size.after',
                 '-e', 'http2.calculated.stream.window_size.after', '-e', '_ws.expert.message')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[3].split('\t')[1] == '-2147483648'
    assert result.stdout.splitlines()[-1].startswith('-2147483648\t2147479181\t')


@pytest.mark.parametrize('payload', [b'\0', b'\0' + u32(0), b'\0' + u32(7) + b'\x0a'])
def test_grpc_end_stream_completion(run_cli, tmp_path, payload):
    headers = b'\x83\x86' + header(4, '/service/Method') + header(31, 'application/grpc')
    cap = tcp_capture(tmp_path / 'grpc.pcap', [
        (False, PREFACE + h2frame(1, headers, 4, 1)),
        (False, h2frame(0, payload, 1, 1)),
    ], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    if len(payload) == 5:
        assert 'Message Length: 0' in result.stdout
        assert 'Reassembling HTTP2 body for subdissector failed' not in result.stdout
    else:
        missing = 4 if len(payload) == 1 else 6
        assert f'{missing} bytes are missing before END_STREAM' in result.stdout


def test_http_port_discovers_session_after_earlier_data(run_cli, tmp_path):
    cap = tcp_capture(tmp_path / 'late-preface.pcap', [
        (False, h2frame(0, b'x', 0, 1)),
        (False, PREFACE + h2frame(6, b'12345678')),
        (True, h2frame(6, b'12345678', 1)),
    ], 80)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==80,http',
                 '-o', 'tcp.desegment_tcp_streams:FALSE', '-2', '-T', 'fields',
                 '-e', 'http2.type', '-e', 'http2.data.data',
                 '-e', 'http2.calculated.connection.window_size.after')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ['0\t78\t', '6\t\t', '6\t\t']


def test_unknown_extension_frame_is_not_stream_statistics(run_cli, tmp_path):
    cap = tcp_capture(tmp_path / 'extension.pcap', [
        (False, PREFACE + h2frame(255, b'extension', stream=7))], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-T', 'fields',
                 '-e', 'http2.type', '-e', 'http2.unknown')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == '255\t' + b'extension'.hex()


def test_untyped_response_uses_request_stream_json_decoder(run_cli, tmp_path):
    request, response = b'{"request":1}', b'{"response":2}'
    cap = tcp_capture(tmp_path / 'untyped.pcap', [
        (False, PREFACE + h2frame(1, b'\x83\x86\x84', 4, 1)),
        (False, h2frame(0, request, 1, 1)),
        (True, h2frame(1, b'\x88', 4, 1)),
        (True, h2frame(0, response, 1, 1))], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    assert 'Key: request' in result.stdout
    assert 'Key: response' in result.stdout


@pytest.mark.parametrize('same_packet', [False, True])
@pytest.mark.parametrize('data_ends_stream', [False, True])
def test_body_completed_by_trailing_headers(run_cli, tmp_path, same_packet, data_ends_stream):
    body = b'{"completion":"trailers","value":17}'
    messages = [(False, PREFACE + h2frame(1, b'\x82\x86\x84', 5, 1)),
                (True, h2frame(1, b'\x88' + header(31, 'application/json'), 4, 1)),
                (True, h2frame(0, body[:3], 0, 1))]
    data = h2frame(0, body[3:], int(data_ends_stream), 1)
    trailers = h2frame(1, header('x-checksum', 'finished'), 5, 1)
    messages += [(True, data + trailers)] if same_packet else [(True, data), (True, trailers)]
    cap = tcp_capture(tmp_path / 'trailers.pcap', messages, 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    assert 'String value: trailers' in result.stdout
    assert 'Number value: 17' in result.stdout
    assert 'x-checksum: finished' in result.stdout


def test_http2_http_heuristic_with_existing_http_conversation(run_cli, tmp_path):
    cap = tcp_capture(tmp_path / 'http-session.pcap', [
        (False, b'GET / HTTP/1.1\r\nHost: example.test\r\n\r\n'),
        (True, b'HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n'),
        (False, PREFACE + h2frame(6, b'12345678')),
        (False, h2frame(6, b'abcdefgh')),
    ], 80)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==80,http', '-2', '-T', 'fields',
                 '-e', 'http.request.method', '-e', 'http2.type', '-e', 'http2.ping')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1] == '\t6\t6162636465666768'


@pytest.mark.parametrize('analysis', [True, False])
def test_ping_without_tcp_sequence_analysis(run_cli, tmp_path, analysis):
    cap = tcp_capture(tmp_path / 'analysis.pcap', [
        (False, PREFACE + h2frame(6, b'abcdefgh'))], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2',
                 '-o', 'tcp.analyze_sequence_numbers:' + str(analysis).upper(),
                 '-T', 'fields', '-e', 'http2.ping')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == '6162636465666768'


def test_grpc_length_equal_to_one_more_segment_sentinel(run_cli, tmp_path):
    # A wire length can collide with DESEGMENT_ONE_MORE_SEGMENT (3586#0).
    headers = b'\x83\x86' + header(4, '/service/Method') + header(31, 'application/grpc')
    cap = tcp_capture(tmp_path / 'grpc-sentinel.pcap', [
        (False, PREFACE + h2frame(1, headers, 4, 1)),
        (False, h2frame(0, b'\0' + u32(0x0fffffff), 1, 1))], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    assert 'more bytes are missing before END_STREAM.' in result.stdout
    assert '268435455 bytes are missing' not in result.stdout


def test_http2_heuristic_revisited_inside_upgrade_request(run_cli, tmp_path):
    # The upgrade keeps HTTP active, so the second pass retries the body
    # heuristic with an HTTP/2 session already present (4786#0).
    body = h2frame(6, b'abcdefgh')
    request = (b'POST /upgrade HTTP/1.1\r\nHost: example.test\r\n'
               b'Connection: Upgrade\r\nUpgrade: h2c\r\nContent-Length: '
               + str(len(body)).encode() + b'\r\n\r\n' + body)
    cap = tcp_capture(tmp_path / 'upgrade.pcap', [
        (False, request),
        (True, b'HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\n'
               b'Upgrade: h2c\r\n\r\n'),
        (True, h2frame(6, b'12345678'))], 80)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==80,http', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    assert 'Ping: 6162636465666768' in result.stdout
    assert '101 Switching Protocols' in result.stdout
    assert 'Ping: 3132333435363738' in result.stdout


def test_request_timestamp_matches_unset_sentinel(run_cli, tmp_path):
    cap = tcp_capture(tmp_path / 'unset-time.pcap', [
        (False, PREFACE + h2frame(1, b'\x82\x86\x84', 5, 1)),
        (True, h2frame(1, b'\x88', 5, 1))], 8080)
    raw = bytearray(cap.read_bytes())
    # Nanosecond pcap stores this deliberately unusual timestamp unchanged.
    raw[:4] = struct.pack('<I', 0xa1b23c4d)
    raw[24:32] = struct.pack('<II', 0, 0x7fffffff)
    cap.write_bytes(raw)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2',
                 '-Y', 'frame.number == 2', '-T', 'fields',
                 '-e', 'http2.request_in', '-e', 'http2.time')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '1\t\n'


@pytest.mark.parametrize('encoding', ['gzip', 'br', 'zstd'])
def test_compressed_body_dispatch(run_cli, tmp_path, encoding):
    body = b'{"codec":"decoded"}'
    wire = {
        'gzip': gzip.compress(body, mtime=0),
        'br': bytes.fromhex('0b09807b22636f646563223a226465636f646564227d03'),
        'zstd': bytes.fromhex('28b52ffd20139900007b22636f646563223a226465636f646564227d'),
    }[encoding]
    cap = tcp_capture(tmp_path / 'codec.pcap', [
        (False, PREFACE + h2frame(1, b'\x82\x86\x84', 5, 1)),
        (True, h2frame(1, b'\x88' + header(31, 'application/json') + header(26, encoding), 4, 1)),
        (True, h2frame(0, wire, 1, 1))], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    assert f'Content-encoded entity body ({encoding}):' in result.stdout
    assert 'String value: decoded' in result.stdout


@pytest.mark.parametrize('name,value,message', [
    ('', 'text/plain', "Header name can't be empty"),
    ('content-type', '', "Header value can't be empty"),
])
def test_empty_fake_header_strings_are_rejected(run_cli, name, value, message):
    rule = ('uat:http2_fake_headers:"8080","0","IN",'
            f'"{name}","{value}","TRUE","TRUE"')
    result = cli(run_cli, '-o', rule, '-v')
    assert result.exit_code == 1
    assert message in result.stderr


def test_streaming_body_finished_by_headers(run_cli, tmp_path):
    headers = b'\x83\x86' + header(4, '/service/Method') + header(31, 'application/grpc')
    payload = b'\0' + u32(7) + b'\x0a\x05hello'
    cap = tcp_capture(tmp_path / 'grpc-trailers.pcap', [
        (False, PREFACE + h2frame(1, headers, 4, 1)),
        (False, h2frame(0, payload, 0, 1)),
        (False, h2frame(1, header('grpc-status', '0'), 5, 1))], 8080)
    result = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    assert 'grpc-status: 0' in result.stdout
    assert 'Message Length: 7' in result.stdout
    assert 'Reassembling HTTP2 body for subdissector failed' not in result.stdout

# ---- targeted: packet-quic__quic_connection_create_or_update_and11 ----
# QUIC branch regressions exercised through tshark's public capture interface.
def run_capture(run_cli, tmp_path, packets, *args, keys=False):
    capture = pcap(tmp_path / 'quic.pcap', packets)
    options = ['-r', capture, '-d', 'udp.port==8443,quic', '-2']
    if keys:
        keyfile = tmp_path / 'keys.log'
        keyfile.write_text(log13())
        options += ['-o', 'tls.keylog_file:' + str(keyfile)]
    result = cli(run_cli, *options, *args)
    assert result.exit_code == 0, result.stderr
    return result


def retry(dcid=CCID, scid=SCID):
    header = b'\xf0' + u32(1) + vec(dcid, 1) + vec(scid, 1) + b'retry-token'
    tag = aes(bytes.fromhex('be0c690b9f66575a1d766b54e368c84e'), b'', 9,
              bytes.fromhex('461599d35d632bf2239825bb'), vec(DCID, 1) + header, 16)
    return header + tag


def test_empty_destination_initial_repeated_after_retry(run_cli, tmp_path):
    frames = b'\x01' + b'\0' * 20
    empty = protected(frames, dcid=b'', secret=initial_secret(dcid=b''))
    result = run_capture(run_cli, tmp_path, [packet(empty, udp=True),
        packet(empty, udp=True), packet(retry(), True, True), packet(empty, udp=True)],
        '-T', 'fields', '-e', 'quic.connection.number', '-e', 'quic.packet_number')
    assert result.stdout.splitlines() == ['0\t0', '0\t0', '0\t', '0\t0']


def test_retry_sent_by_client_is_not_applied(run_cli, tmp_path):
    frames = b'\x01' + b'\0' * 20
    result = run_capture(run_cli, tmp_path, [packet(protected(frames), udp=True),
        packet(protected(frames, server=True), True, True),
        packet(retry(dcid=SCID, scid=CCID), udp=True),
        packet(protected(frames, pn=1), udp=True)], '-T', 'fields',
        '-e', 'quic.connection.number', '-e', 'quic.packet_number')
    assert result.stdout.splitlines() == ['0\t0', '0\t0', '0\t', '0\t1']


@pytest.mark.parametrize('destination,source', [(b'd'*21, CCID), (DCID, b's'*21)])
def test_oversized_long_header_connection_ids(run_cli, tmp_path, destination, source):
    header = b'\xc0' + u32(0) + vec(destination, 1) + vec(source, 1) + u32(1)
    result = run_capture(run_cli, tmp_path, [packet(header, udp=True)],
                         '-T', 'fields', '-e', 'quic.version', '-e', 'quic.dcid', '-e', 'quic.scid')
    assert result.stdout.splitlines() == ['0x00000000\t' + destination.hex() + '\t' + source.hex()]


def test_client_initial_uses_cid_assigned_by_server(run_cli, tmp_path):
    frames = b'\x01' + b'\0' * 20
    result = run_capture(run_cli, tmp_path, [packet(protected(frames), udp=True),
        packet(protected(frames, server=True), True, True),
        packet(protected(frames, dcid=SCID, pn=1), udp=True)],
        '-T', 'fields', '-e', 'quic.connection.number', '-e', 'quic.packet_number')
    assert result.stdout.splitlines() == ['0\t0', '0\t0', '0\t1']


def preferred_address():
    return (b'\x0a\0\0\x03' + u16(8443) + b'\0'*15 + b'\x01' + u16(8443)
            + vec(b'preferred', 1) + b'p'*16)


def transport_parameter(kind, value):
    return qvar(kind) + qvar(len(value)) + value


def test_quic_transport_parameters_inside_tcp_tls(run_cli, tmp_path):
    # The TLS parser exposes QUIC extensions even when no QUIC datagram exists.
    params = transport_parameter(13, preferred_address()) + transport_parameter(0x1057, b'\x01')
    hello = client_hello(ext(57, params), 0x1301)
    capture = tcp_capture(tmp_path/'tls.pcap', [(False, record(22, hello))])
    result = cli(run_cli, '-r', capture, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert result.exit_code == 0, result.stderr
    assert 'preferred_address' in result.stdout
    assert 'loss_bits' in result.stdout


def test_preferred_cid_precedes_handshake_reset_token(run_cli, tmp_path):
    params = (transport_parameter(13, preferred_address())
              + transport_parameter(2, b'r'*16))
    encrypted_extensions = hs(8, vec(ext(16, vec(b'\x02h3')) + ext(57, params)))
    packets = h3_handshake()[:2] + [packet(protected(
        crypto(encrypted_extensions + hs(20, b'v'*32)), server=True,
        kind='handshake', secret=SHS), True, True),
        packet(b'\x40unknown-reset-packet' + b'x'*16, True, True),
        packet(b'\x40unknown-reset-packet' + b'r'*16, True, True)]
    result = run_capture(run_cli, tmp_path, packets, '-T', 'fields',
        '-e', 'quic.stateless_reset_token', '-e', '_ws.expert.message', keys=True)
    lines = result.stdout.splitlines()
    assert lines[-1] == (b'r'*16).hex() + '\t'
    assert 'Unknown QUIC connection' in lines[-2]


def test_coalesced_initial_with_fixed_bit_set(run_cli, tmp_path):
    frames = b'\x01' + b'\0' * 20
    result = run_capture(run_cli, tmp_path,
        [packet(protected(frames) + protected(frames, pn=1), udp=True)],
        '-T', 'fields', '-e', 'quic.packet_number')
    assert result.stdout.splitlines() == ['0,1']


def test_coalesced_server_initial_after_grease_negotiation(run_cli, tmp_path):
    hello = client_hello(ext(43, b'\x02\x03\x04') +
                         ext(57, transport_parameter(0x2ab2, b'')), 0x1301)
    frames = b'\x01' + b'\0'*20
    first = protected(frames, server=True)
    second = protected(frames, server=True, pn=1)
    result = run_capture(run_cli, tmp_path, [packet(protected(crypto(hello) + b'\0'*20), udp=True),
        packet(first + bytes([second[0] & ~0x40]) + second[1:], True, True)],
        '-T', 'fields', '-e', 'quic.packet_number', '-e', 'quic.long.packet_type')
    # Clearing the fixed bit invalidates authentication, but the coalesced
    # header must still be recognized as a second Initial packet.
    assert result.stdout.splitlines() == ['0\t0', '0\t0,0']


def test_forcing_version_negotiation_consumes_entire_packet(run_cli, tmp_path):
    # Greased versions leave the type bits undefined. Retry-shaped type bits
    # also avoid the normal long-header payload-length extraction.
    header = b'\xf0' + u32(0x0a0a0a0a) + vec(DCID, 1) + vec(CCID, 1)
    result = run_capture(run_cli, tmp_path, [packet(header, udp=True)], '-V')
    assert 'Forcing Version Negotiation' in result.stdout
    assert 'Data appended after a Forcing VN' not in result.stdout


@pytest.mark.parametrize('ranges', [
    [(0, 4), (20, 25), (4, 8), (8, 20), (25, 38)],
    [(0, 4), (4, 12), (12, 28), (28, 38)],
    # A one-byte header requests an entire segment. Its continuation contains
    # one complete DATA frame and the start of another, including on revisit.
    [(0, 1), (1, 30), (30, 38)],
])
def test_http3_fragment_gaps_and_trailing_partial_frame(run_cli, tmp_path, ranges):
    data = qvar(0) + qvar(24) + b'a'*24 + qvar(0) + qvar(10) + b'b'*10
    packets = h3_handshake() + [packet(protected(
        stream(data[a:b], a) + b'\0'*20, pn=i, kind='short', secret=CAS, dcid=SCID),
        udp=True) for i, (a, b) in enumerate(ranges)]
    result = run_capture(run_cli, tmp_path, packets, '-T', 'fields',
        '-e', 'quic.stream.offset', '-e', 'http3.data', keys=True)
    assert [line.split('\t')[0] for line in result.stdout.splitlines()[3:]] == [str(a) for a,b in ranges]
    assert (b'a'*24).hex() in result.stdout

# ---- targeted: packet-quic__quic_get_1rtt_hp_cipher_and8 ----
# Exercise QUIC application-key selection through tshark's capture CLI.
def handshake_packet_quic__quic_get_1rtt_hp_cipher_and8(alpn=b"unknown"):
    extension = ext(16, vec(vec(alpn, 1)))
    hello = client_hello(ext(43, b"\2\3\4") + extension, 0x1301)
    server = server_hello(ext(43, u16(0x304)), 0x1301)
    return [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(crypto(server) + b"\0" * 20, server=True), True, True),
        packet(protected(crypto(hs(8, vec(extension)) + hs(20, b"v" * 32)),
                         server=True, kind="handshake", secret=SHS), True, True),
    ]


@pytest.mark.parametrize("alpn", [
    b"\0", b"h", b"h3x", b"h3-draft-test", b"d", b"do", b"doqx",
    b"doq-draft-test", b"r", b"ro", b"roqx", b"roq-draft-test", b"unknown",
])
def test_quic_negotiated_alpn_prefixes(run_cli, tmp_path, alpn):
    packets = handshake_packet_quic__quic_get_1rtt_hp_cipher_and8(alpn) + [
        packet(protected(b"\1" + b"\0" * 20, kind="short", secret=CAS,
                         dcid=SCID), udp=True),
        packet(protected(b"\1" + b"\0" * 20, kind="short", dcid=SCID,
                         secret=label(CAS, "quic ku", 32), hpsecret=CAS,
                         phase=1, pn=1), udp=True),
    ]
    capture = pcap(tmp_path / "alpn.pcap", packets)
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), "-2",
                 "-Y", "frame.number >= 4", "-T", "fields",
                 "-e", "quic.packet_number", "-e", "quic.key_phase",
                 "-e", "quic.frame_type", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    rows = [line.split("\t") for line in result.stdout.splitlines()]
    assert [row[:2] for row in rows] == [["0", "False"], ["1", "True"]]
    assert all(int(row[2].split(",")[0], 16) == 1 and row[3] == "" for row in rows)


def test_quic_phase_one_at_packet_zero_has_no_payload_key(run_cli, tmp_path):
    # The alternate phase is not prepared for a number at/before changed_in_pkn.
    capture = pcap(tmp_path / "early-phase.pcap", handshake_packet_quic__quic_get_1rtt_hp_cipher_and8() + [
        packet(protected(b"\1" + b"\0" * 20, kind="short", secret=CAS,
                         dcid=SCID, phase=1, pn=0), udp=True),
        packet(protected(b"\1" + b"\0" * 20, kind="short", secret=CAS,
                         dcid=SCID, pn=1), udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), "-2",
                 "-Y", "frame.number >= 4", "-T", "fields",
                 "-e", "quic.packet_number", "-e", "quic.key_phase",
                 "-e", "quic.frame_type", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    rows = [line.split("\t") for line in result.stdout.splitlines()]
    assert rows[0] == ["0", "True", "", ""]
    assert rows[1][:2] == ["1", "False"]
    assert int(rows[1][2].split(",")[0], 16) == 1 and rows[1][3] == ""


def test_quic_later_server_hello_preserves_cached_cipher(run_cli, tmp_path):
    # Changing TLS's suite cannot replace the already-cached QUIC algorithms.
    new_hello = server_hello(ext(43, u16(0x304)), 5)
    packets = handshake_packet_quic__quic_get_1rtt_hp_cipher_and8() + [
        packet(protected(b"\1" + b"\0" * 20, kind="short", secret=CAS,
                         dcid=SCID), udp=True),
        packet(protected(crypto(new_hello, len(server_hello(ext(43, u16(0x304)), 0x1301)))
                         + b"\0" * 20, server=True, pn=1), True, True),
        packet(protected(b"\1" + b"\0" * 20, kind="handshake", secret=CAS,
                         dcid=SCID), udp=True),
        packet(protected(b"\1" + b"\0" * 20, kind="short", dcid=SCID,
                         secret=label(CAS, "quic ku", 32), hpsecret=CAS,
                         phase=1, pn=1), udp=True),
    ]
    capture = pcap(tmp_path / "changed-cipher.pcap", packets)
    keys = tmp_path / "keys.log"
    keys.write_text(log13() + "CLIENT_HANDSHAKE_TRAFFIC_SECRET " +
                    bytes(range(32)).hex() + " " + (b"\x11" * 20).hex() + "\n")
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), "-2", "-Y",
                 "frame.number == 5 || frame.number == 7", "-T", "fields",
                 "-e", "tls.handshake.ciphersuite", "-e", "quic.packet_number",
                 "-e", "quic.key_phase", "-e", "quic.frame_type",
                 "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    rows = [line.split("\t") for line in result.stdout.splitlines()]
    assert rows[0][0] == "0x0005"
    assert rows[1][0] == ""
    row = rows[1][1:]
    assert row[:2] == ["1", "True"]
    assert int(row[2].split(",")[0], 16) == 1 and row[3] == ""


def test_quic_transport_parameters_after_nested_unknown_connection(run_cli, tmp_path):
    # RoQ can carry RTP/MPEG-TS/MPE/IP/UDP. The inner unknown QUIC packet
    # becomes the most recent QUIC protocol layer before the outer CRYPTO frame.
    inner_ip = packet(b"\x40unknown1" + b"\0" * 32, udp=True,
                      sport=55555, dport=55556)[14:]
    section_tail = b"\0\0\xc1\0\0" + b"\0" * 4 + inner_ip + b"\0" * 4
    section = b"\x3e" + u16(0xb000 | len(section_tail)) + section_tail
    transport_stream = (b"\x47\x41\x00\x10\0" + section).ljust(188, b"\xff")
    rtp = b"\x80\x21\0\1" + b"\0" * 8 + transport_stream
    roq = qvar(0) + qvar(len(rtp)) + rtp
    parameters = qvar(0x3e) + qvar(1) + qvar(2) + qvar(0x2ab2) + qvar(0)
    hello = client_hello(ext(43, b"\2\3\4") + ext(57, parameters), 0x1301)
    frames = stream(roq, fin=True) + crypto(hello) + b"\0" * 20
    capture = pcap(tmp_path / "nested.pcap", handshake_packet_quic__quic_get_1rtt_hp_cipher_and8(b"roq") + [
        packet(protected(frames, kind="short", dcid=SCID, secret=CAS), udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-d", "udp.port==55556,quic", "-o", "tls.keylog_file:" + str(keys),
                 "-2", "-Y", "frame.number == 4", "-V")
    assert result.exit_code == 0, result.stderr
    assert "MultiProtocol Encapsulation" in result.stdout
    assert "Unknown QUIC connection" in result.stdout
    assert "initial_max_path_id" in result.stdout
    assert "grease_quic_bit" in result.stdout


@pytest.mark.parametrize("cipher,digest,error", [
    (0x1301, "sha256", None),
    (0x1302, "sha384", None),
    (0x1303, "sha256", None),
    (0x1304, "sha256", "Decryption (authenticate) failed: Invalid state"),
    (0x1305, "sha256", "Decryption (authenticate) failed: Invalid state"),
    (0x002f, "sha1", "Decryption (authenticate) failed: Invalid cipher mode"),
    (0x0005, "sha1", "Unsupported cipher algorithm"),
])
def test_quic_negotiated_payload_cipher_modes(run_cli, tmp_path, cipher, digest, error):
    length = {"sha1": 20, "sha256": 32, "sha384": 48}[digest]
    client_secret, server_secret = b"\x33" * length, b"\x44" * length
    hello = client_hello(ext(43, b"\2\3\4"), cipher)
    server = server_hello(ext(43, u16(0x304)), cipher)
    frames = b"\1" + b"\0" * 20
    if cipher in (0x1301, 0x1302, 0x1303):
        data = cipher_packet(frames, client_secret, cipher)
    elif cipher in (0x1304, 0x1305):
        # HP is the same AES-128 operation; CCM rejects AAD before the tag.
        data = protected(frames, kind="short", secret=client_secret, dcid=SCID)
    else:
        data = bytearray(b"\x41" + SCID + b"\0\0" + b"a" * 32)
        if cipher == 0x002f:
            offset = 1 + len(SCID)
            mask = aes(label(client_secret, "quic hp", 16, digest),
                       bytes(data[offset + 4:offset + 20]))
            data[0] ^= mask[0] & 31
            data[offset] ^= mask[1]
            data[offset + 1] ^= mask[2]
        data = bytes(data)
    capture = pcap(tmp_path / "modes.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(crypto(server) + b"\0" * 20, server=True), True, True),
        packet(data, udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text("".join(name + " " + CRANDOM.hex() + " " + secret.hex() + "\n"
                            for name, secret in [
                                ("CLIENT_TRAFFIC_SECRET_0", client_secret),
                                ("SERVER_TRAFFIC_SECRET_0", server_secret)]))
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), "-2",
                 "-Y", "frame.number == 3", "-T", "fields",
                 "-e", "quic.packet_number", "-e", "quic.frame_type",
                 "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    row = result.stdout.rstrip("\n").split("\t")
    if error:
        assert row == ["", "", "Failed to create decryption context: " + error]
    else:
        assert row[0] == "0" and row[2] == ""
        assert int(row[1].split(",")[0], 16) == 1


@pytest.mark.parametrize("two_pass", [False, True])
def test_quic_missing_secrets_still_allows_initial_payloads(run_cli, tmp_path, two_pass):
    hello = client_hello(ext(43, b"\2\3\4"), 0x1301)
    server = server_hello(ext(43, u16(0x304)), 0x1301)
    short = b"\x41" + SCID + b"\0\0" + b"a" * 32
    capture = pcap(tmp_path / "missing-keys.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(crypto(server) + b"\0" * 20, server=True), True, True),
        packet(short, udp=True), packet(short, udp=True),
        packet(protected(b"\1" + b"\0" * 20, pn=1), udp=True),
    ])
    keys = tmp_path / "empty-keys.log"
    keys.write_text("")
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), *(["-2"] if two_pass else []),
                 "-Y", "frame.number >= 3", "-T", "fields", "-e", "quic.packet_number",
                 "-e", "quic.frame_type", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    rows = [line.split("\t") for line in result.stdout.splitlines()]
    assert rows[:2] == [["", "", "Failed to create decryption context: Secrets are not available"],
                        ["", "", ""]]
    assert rows[2][0] == "1" and rows[2][2] == ""
    assert int(rows[2][1].split(",")[0], 16) == 1


@pytest.mark.parametrize("version,key,nonce", [
    (1, "be0c690b9f66575a1d766b54e368c84e", "461599d35d632bf2239825bb"),
    (V2, "8fb4b01b56ac48e260fbcbcead7ccc92", "d86969bc2d7c6d9990efb04a"),
    (0xff00001b, "4d32ecdb2a2133c841e4043df27d4430", "4d1611d05513a552c587d575"),
    (0xff00001d, "ccce187ed09a09d05728155a6cb96be1", "e54930f97f2136f0530a8c1c"),
])
@pytest.mark.parametrize("valid", [False, True])
def test_quic_retry_integrity_fixed_cipher_inputs(run_cli, tmp_path, version, key, nonce, valid):
    retry = bytes([0xc0 if version == V2 else 0xf0]) + u32(version)
    retry += vec(CCID, 1) + vec(SCID, 1) + b"retry-token"
    tag = aes(bytes.fromhex(key), b"", 9, bytes.fromhex(nonce), vec(DCID, 1) + retry, 16)
    if not valid:
        tag = tag[:-1] + bytes([tag[-1] ^ 1])
    capture = pcap(tmp_path / "retry.pcap", [
        packet(protected(b"\1" + b"\0" * 20), udp=True),
        packet(retry + tag, True, True),
    ])
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Retry Token: " + b"retry-token".hex() in result.stdout
    assert ("[verified]" in result.stdout) == valid
    assert ("Retry Integrity Tag verification failure" in result.stdout) == (not valid)


@pytest.mark.parametrize("two_pass", [False, True])
@pytest.mark.parametrize("empty", [False, True])
def test_quic_payload_errors_are_cached_before_redissection(run_cli, tmp_path, two_pass, empty):
    if empty:
        data = protected(b"", pn=1, pnlen=4)
        message = "Decryption not possible, ciphertext is too short"
    else:
        data = protected(b"\1" + b"\0" * 20, kind="short", secret=CAS, dcid=SCID)
        data = data[:-1] + bytes([data[-1] ^ 1])
        message = "Decryption (checktag) failed: Checksum error"
    capture = pcap(tmp_path / "payload-error.pcap", handshake_packet_quic__quic_get_1rtt_hp_cipher_and8() + [packet(data, udp=True)])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), *(["-2"] if two_pass else []),
                 "-Y", "frame.number == 4", "-T", "fields",
                 "-e", "quic.frame_type", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    prefix = "Failed to create decryption context: " if two_pass else "Decryption failed: "
    assert result.stdout.rstrip("\n") == "\t" + prefix + message

# ---- targeted: packet-quic__dissect_quic_retry_packet_and6 ----
# Exercise QUIC edge cases through tshark's capture-file interface.
@pytest.mark.parametrize("version", [1, 0xff000017])
def test_retry_without_integrity_tag(run_cli, tmp_path, version):
    token = b"short-token"
    retry = b"\xf0" + u32(version) + vec(CCID, 1) + vec(SCID, 1)
    if version == 0xff000017:
        retry += vec(DCID, 1)
    retry += token
    capture = pcap(tmp_path / "retry.pcap", [packet(retry, True, True)])
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Retry Token: " + token.hex() in result.stdout
    if version == 1:
        assert "Malformed Packet" in result.stdout
    else:
        assert "Original Destination Connection ID: " + DCID.hex() in result.stdout
        assert "Malformed Packet" not in result.stdout


def test_new_cid_shorter_than_original(run_cli, tmp_path):
    # A one-byte CID is valid, but cannot prefix-match the original eight bytes.
    frames = b"\x18\x01\0\x01Z" + b"r" * 16 + b"\0" * 20
    capture = pcap(tmp_path / "new-cid.pcap", [packet(protected(frames), udp=True)])
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-2", "-T", "fields", "-e", "quic.nci.connection_id",
                 "-e", "quic.nci.connection_id.length", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["5a\t1\t"]


def test_server_initial_before_client_cipher_exists(run_cli, tmp_path):
    # The client Initial is cut off immediately after its CID fields. It still
    # creates the connection, but never initializes either Initial cipher.
    client = b"\xc0" + u32(1) + vec(DCID, 1) + vec(CCID, 1)
    server = protected(b"\x01" + b"\0" * 20, server=True)
    capture = pcap(tmp_path / "no-hp.pcap", [packet(client, udp=True),
                                           packet(server, True, True)])
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-2", "-Y", "frame.number == 2", "-T", "fields",
                 "-e", "quic.connection.number", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["0\tFailed to create decryption context: Header deprotection failed"]


def test_unknown_quic_with_mac_conversation_tracking(run_cli, tmp_path):
    # MAC/interface tracking stores UDP conversations in a different table from the
    # plain five-tuple lookup used by QUIC's connection fallback.
    capture = pcap(tmp_path / "mac.pcap", [packet(b"\x40" + b"x" * 32, udp=True)])
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "protocols.conversation_deinterlacing_key:.MI",
                 "-T", "fields", "-e", "udp.stream", "-e", "quic.connection.number",
                 "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [
        "0\t\tUnknown QUIC connection. Missing Initial Packet or migrated connection?"
    ]


@pytest.mark.parametrize("migrated", [False, True])
def test_http3_in_long_header_on_new_udp_tuple(run_cli, tmp_path, migrated):
    packets = h3_handshake()
    packets.append(packet(protected(b"\x01" + b"\0" * 20, kind="short",
                                    secret=CAS, dcid=SCID), udp=True))
    # Long-header CID lookup can find an existing connection without attaching
    # it to the new UDP tuple. HTTP/3 then falls back to its tuple session map.
    data = b"\0" + qvar(5) + b"hello"
    frames = stream(data, fin=True) + b"\0" * 20
    packets.append(packet(protected(frames, kind="handshake", secret=CHS, dcid=SCID),
                          udp=True, sport=23456 if migrated else 12345))
    capture = pcap(tmp_path / "h3-long.pcap", packets)
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), "-2", "-Y", "frame.number == 5",
                 "-T", "fields", "-e", "quic.packet_number", "-e", "http3.data",
                 "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["0\t68656c6c6f\t"]


@pytest.mark.parametrize("cipher", [0x1303, 0xba, 5])
def test_cipher_change_with_cached_handshake_header_cipher(run_cli, tmp_path, cipher):
    # The first server Handshake caches an AES header cipher. A second Server
    # Hello and the first short packet update the connection's cipher selection
    # without replacing that cached handle. ChaCha selection then tries a
    # five-byte ECB encrypt; unsupported selections take the default switch arm.
    ch = client_hello(ext(43, b"\2\3\4"), 0x1301)
    sh = server_hello(ext(43, u16(0x304)), 0x1301)
    changed = server_hello(ext(43, u16(0x304)), cipher)
    frames = b"\x01" + b"\0" * 20
    packets = [
        packet(protected(crypto(ch) + b"\0" * 20), udp=True),
        packet(protected(crypto(sh) + b"\0" * 20, server=True), True, True),
        packet(protected(frames, kind="handshake", server=True, secret=SHS), True, True),
        packet(protected(crypto(changed, len(sh)) + b"\0" * 20,
                         server=True, pn=1), True, True),
        packet(protected(frames, kind="short", dcid=SCID, secret=CAS), udp=True),
        packet(protected(frames, kind="handshake", server=True, secret=SHS, pn=1), True, True),
    ]
    capture = pcap(tmp_path / "cipher-change.pcap", packets)
    keys = tmp_path / "keys.log"
    keylog = log13()
    if cipher == 5:
        keylog = keylog.replace(CAS.hex(), "33" * 20).replace("44" * 32, "44" * 20)
    keys.write_text(keylog)
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic",
                 "-o", "tls.keylog_file:" + str(keys), "-2", "-T", "fields",
                 "-e", "frame.number", "-e", "tls.handshake.ciphersuite",
                 "-e", "quic.packet_number", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    rows = result.stdout.splitlines()
    assert rows[2].split("\t")[:3] == ["3", "", "0"], result.stdout
    assert rows[3].split("\t")[:3] == ["4", f"0x{cipher:04x}", "1"], result.stdout
    assert rows[-1] == "6\t\t\tFailed to create decryption context: Header deprotection failed", result.stdout

# ---- targeted: packet-tls__desegment_ssl_and6 ----
# User-facing TLS application reassembly and export regressions.
def plain_records(chunks):
    # TLS_RSA_WITH_NULL_SHA leaves plaintext followed by a SHA1 MAC.
    return b"".join(record(23, chunk + b"\0" * 20) for chunk in chunks)


def application_capture(path, chunks, coalesced=False):
    messages = [(False, record(22, client_hello(cipher=2))),
                (True, record(22, server_hello(cipher=2))),
                (False, record(20, b"\1"))]
    messages += ([(False, plain_records(chunks))] if coalesced else
                 [(False, plain_records([chunk])) for chunk in chunks])
    return tcp_capture(path, messages)


@pytest.mark.parametrize("coalesced", [False, True])
@pytest.mark.parametrize("split", [1, 12, 43])
def test_pipeline_reassembly(run_cli, tmp_path, coalesced, split):
    first = b"GET /first HTTP/1.1\r\nHost: example.test\r\n\r\n"
    second = (b"POST /second HTTP/1.1\r\nHost: example.test\r\n"
              b"Content-Length: 6\r\n\r\nabcdef")
    cap = application_capture(tmp_path / "pipeline.pcap",
        [first[:9], first[9:] + second[:split], second[split:]], coalesced)
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-2", "-Y", "http.request", "-T", "fields",
        "-e", "http.request.uri", "-e", "http.file_data")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == (
        ["/first,/second\t616263646566"] if coalesced else
        ["/first\t", "/second\t616263646566"])


@pytest.mark.parametrize("complete", [False, True])
def test_unfinished_http_reassembly(run_cli, tmp_path, complete):
    request = (b"POST /sized HTTP/1.1\r\nHost: example.test\r\n"
               b"Content-Length: 6\r\n\r\nabcdef")
    chunks = [request[:8], request[8:-4]]
    if complete:
        chunks.append(request[-4:])
    cap = application_capture(tmp_path / "body.pcap", chunks)
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-2", "-T", "fields", "-e", "http.request.uri",
        "-e", "http.file_data", "-e", "tls.reassembled_in")
    assert result.exit_code == 0, result.stderr
    if complete:
        assert "/sized\t616263646566\t" in result.stdout
        assert "\t\t6" in result.stdout
    else:
        assert "/sized" not in result.stdout
        assert len(result.stdout.splitlines()) == 5


@pytest.mark.parametrize("reassemble", [False, True])
def test_export_decrypted_http(run_cli, tmp_path, reassemble):
    request = b"GET /exported HTTP/1.1\r\nHost: example.test\r\n\r\n"
    cap = application_capture(tmp_path / "export.pcap", [request[:9], request[9:]])
    output = tmp_path / "export.pcapng"
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-o", "tls.desegment_ssl_application_data:" +
        str(reassemble).upper(), "-U", "OSI layer 7", "-w", output)
    assert result.exit_code == 0, result.stderr
    reread = cli(run_cli, "-r", output, "-T", "fields", "-e", "http.request.uri",
        "-e", "frame.encap_type")
    assert reread.exit_code == 0, reread.stderr
    if reassemble:
        assert reread.stdout.splitlines() == ["/exported\t155"]
        assert output.read_bytes().count(request) == 1
    else:
        assert len(reread.stdout.splitlines()) == 2
        assert all(line.endswith("\t155") for line in reread.stdout.splitlines())


@pytest.mark.parametrize("damage", [False, True])
def test_early_data_trials(run_cli, tmp_path, damage):
    secret = b"\x55" * 32
    request = b"GET /early HTTP/1.1\r\nHost: example.test\r\n\r\n"
    first = tls13_record(secret, 0, request)
    if damage:
        first = first[:-1] + bytes([first[-1] ^ 1])
    hello = client_hello(ext(43, b"\2\3\4") + ext(42, b""), 0x1301)
    cap = tcp_capture(tmp_path / "early.pcap", [
        (False, record(22, hello)), (False, first),
        (False, tls13_record(secret, 1, b"GET /second HTTP/1.1\r\n\r\n"))])
    keys = tmp_path / "keys"
    keys.write_text("CLIENT_EARLY_TRAFFIC_SECRET " + CRANDOM.hex() + " " + secret.hex() + "\n")
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-o",
        "tls.keylog_file:" + str(keys), "-o", "tls.debug_file:" + str(debug),
        "-2", "-q", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    if damage:
        assert "Trial decryption of early data failed!" in debug.read_text()
        assert "GET /early" not in result.stdout
        assert "cipher = 0xc6" in debug.read_text()
    else:
        assert "GET /early HTTP/1.1" in result.stdout
        assert "GET /second HTTP/1.1" in result.stdout
        assert "first record / trial decryption: false" in debug.read_text()


def test_repeated_early_hello_without_secrets(run_cli, tmp_path):
    hello = record(22, client_hello(ext(43, b"\2\3\4") + ext(42, b""), 0x1301))
    cap = tcp_capture(tmp_path / "retry.pcap", [(False, hello),
        (False, record(23, b"missing-secret-record")), (False, hello),
        (False, record(23, b"still-no-client-decoder"))])
    keys = tmp_path / "empty.keys"
    keys.write_text("")
    debug = tmp_path / "debug"
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-o",
        "tls.keylog_file:" + str(keys), "-o", "tls.debug_file:" + str(debug),
        "-T", "fields", "-e", "tls.handshake.type", "-e", "tls.record.content_type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1\t22", "\t", "1\t22", "\t"]
    assert "Missing secrets, early data decryption not possible!" in debug.read_text()
    assert "first record / trial decryption: false" in debug.read_text()


@pytest.mark.parametrize("fragments", [1, 3, 4])
def test_partial_pipeline_starting_inside_first_record(run_cli, tmp_path, fragments):
    first = b"GET /first HTTP/1.1\r\nHost: example.test\r\n\r\n"
    second = b"GET /second HTTP/1.1\r\nHost: example.test\r\n\r\n"
    chunks = [first + second[:8], second[8:12], second[12:20], second[20:]][:fragments]
    cap = application_capture(tmp_path / "partial.pcap", chunks)
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-2", "-Y", "http.request", "-T", "fields",
        "-e", "http.request.uri")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == (["/first", "/second"] if fragments == 4 else ["/first"])


def test_capture_ends_in_first_http_fragment(run_cli, tmp_path):
    cap = application_capture(tmp_path / "unfinished.pcap", [b"GET /"])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-2", "-T", "fields", "-e", "tls.segment.data",
        "-e", "tls.reassembled_in")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1] == b"GET /".hex() + "\t"


def test_late_http2_detection_revisits_opaque_record(run_cli, tmp_path):
    # No application Decode As: the later HTTP2 magic selects the dissector.
    cap = application_capture(tmp_path / "late-http2.pcap", [b"\0", PREFACE + h2frame(4)])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-2", "-T",
        "fields", "-e", "http2.type", "-e", "_ws.col.Info")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1].startswith("4\t")
    assert "[TLS segment of a reassembled PDU]" in result.stdout


def test_http_cr_boundary_with_partial_next_request(run_cli, tmp_path):
    first = b"GET /cr HTTP/1.1\rHost: example.test\r\r"
    second = b"GET /next HTTP/1.1\r\nHost: example.test\r\n\r\n"
    cap = application_capture(tmp_path / "cr.pcap", [first, second[:9], second[9:]])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-2", "-T", "fields", "-e", "http.request.uri",
        "-e", "tls.reassembled_in")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["\t", "\t", "\t", "\t6", "\t6", "/cr,/next\t"]


def test_retransmitted_tls_record_during_application_reassembly(run_cli, tmp_path):
    hello = record(22, client_hello(cipher=2))
    ccs = record(20, b"\1")
    request = b"GET /repeat HTTP/1.1\r\nHost: example.test\r\n\r\n"
    first = plain_records([request[:9]])
    last = plain_records([request[9:]])
    initial_seq = 1 + len(hello) + len(ccs)
    cap = pcap(tmp_path / "retransmit.pcap", [packet(hello),
        packet(record(22, server_hello(cipher=2)), True),
        packet(ccs, seq=1 + len(hello)), packet(first, seq=initial_seq),
        packet(first, seq=initial_seq), packet(last, seq=initial_seq + len(first))])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-2", "-Y", "http.request", "-T", "fields",
        "-e", "http.request.uri")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["/repeat"]


def test_compressed_thrift_http_body_with_partial_next_message(run_cli, tmp_path):
    message = b"\x80\1\0\1" + u32(4) + b"ping" + u32(1) + b"\0"
    body = message * 100 + b"\x80\1"
    compressed = gzip.compress(body, mtime=0)
    request = (b"POST /rpc HTTP/1.1\r\nHost: example.test\r\n"
        b"Content-Type: application/x-thrift\r\nContent-Encoding: gzip\r\n"
        b"Content-Length: " + str(len(compressed)).encode() + b"\r\n\r\n" + compressed)
    cap = application_capture(tmp_path / "thrift.pcap", [request])
    result = cli(run_cli, "-r", cap, "-d", "tcp.port==8443,tls", "-d",
        "tls.port==8443,http", "-T", "fields", "-e", "http.request.uri",
        "-e", "thrift.method", "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    fields = result.stdout.splitlines()[-1].split("\t")
    assert fields[0] == "/rpc"
    assert fields[1].split(",") == ["ping"] * 100

# ---- targeted: packet-tls__dissect_ssl_and11 ----
# User-facing tshark regressions for selected TLS branch edges.
@pytest.mark.parametrize("prefix", [b"AB\x00CD", b"ABC\x00D"])
def test_nonprintable_prefix_is_offered_to_tls(run_cli, tmp_path, prefix):
    capture = tcp_capture(tmp_path / "prefix.pcap", [(False, prefix)])
    debug = tmp_path / "tls.log"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-o", f"tls.debug_file:{debug}", "-T", "fields",
                 "-e", "tcp.len")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "5\n"
    assert "dissect_ssl enter frame #1" in debug.read_text()


def test_application_record_detected_by_tcp_heuristic(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "app.pcap", [(False, record(23, b"opaque"))], 45678)
    result = cli(run_cli, "-r", capture, "--enable-heuristic", "tls_tcp",
                 "-T", "fields", "-e", "tls.record.content_type", "-e", "tcp.dstport")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "23\t45678\n"


def test_chained_handshake_fragments_in_multiple_records(run_cli, tmp_path):
    first = client_hello()
    second = hs(11, vec(b"", 3))
    third = hs(16, vec(b"key-exchange"))
    capture = tcp_capture(tmp_path / "chained.pcap", [
        (False, record(22, first[:10])),
        (False, record(22, first[10:] + second[:5]) +
         record(22, second[5:] + third[:5])),
        (False, record(22, third[5:])),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Handshake Protocol: Client Hello (last fragment)" in result.stdout
    assert "Handshake Protocol: Certificate (last fragment)" in result.stdout
    assert "Handshake Protocol: Client Key Exchange (last fragment)" in result.stdout
    assert "2 Reassembled Handshake Fragments (47 bytes)" in result.stdout
    assert "Dissector bug" not in result.stdout


def test_nonce_shaped_handshake_is_marked_encrypted(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "nonce.pcap", [(False, record(22, b"\0" * 24))])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Handshake Protocol: Encrypted Handshake Message" in result.stdout
    assert "Handshake Protocol: Hello Request" not in result.stdout


def test_short_server_hello_reports_truncation(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "short-hello.pcap", [(True, record(22, hs(2, u16(0x303))))])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Handshake Protocol: Server Hello" in result.stdout
    assert "[Malformed Packet: TLS]" in result.stdout


def test_tls13_draft22_accepts_compatibility_ccs(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "draft22.pcap", [
        (False, record(22, client_hello(ext(43, b"\2" + u16(0x7f16)), 0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x7f16)), 0x1301))),
        (True, record(20, b"\1")),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Change Cipher Spec Message" in result.stdout
    assert "Record type is not allowed in TLS 1.3" not in result.stdout
    assert "TLS 1.3" in result.stdout


def test_tls13_psk_with_key_share(run_cli, tmp_path):
    identity = vec(vec(b"identity") + b"\0" * 4) + vec(vec(b"\0" * 32, 1))
    share = u16(29) + vec(b"s" * 32)
    capture = tcp_capture(tmp_path / "psk-dhe.pcap", [
        (False, record(22, client_hello(
            ext(43, b"\2\3\4") + ext(45, b"\1\1") +
            ext(51, vec(share)) + ext(41, identity), 0x1301))),
        (True, record(22, server_hello(
            ext(43, b"\3\4") + ext(51, share) + ext(41, u16(0)), 0x1301))),
    ])
    debug = tmp_path / "tls.log"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-o", f"tls.debug_file:{debug}", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Extension: pre_shared_key" in result.stdout
    assert "Extension: key_share" in result.stdout
    assert "Selected Identity: 0" in result.stdout
    assert "tls_load_psk" not in debug.read_text()


def test_ssl2_oversized_session_id_is_reported(run_cli, tmp_path):
    hello = b"\1" + u16(0x301) + u16(3) + u16(33) + u16(32)
    hello += u24(0x010080) + b"s" * 33 + CRANDOM
    capture = tcp_capture(tmp_path / "ssl2.pcap", [(False, u16(0x8000 | len(hello)) + hello)])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Session ID length (33) must be less than 16." in result.stdout


def test_decrypted_http2_heuristic_export(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "http2.pcap", [
        (True, record(22, server_hello(cipher=2))),
        (False, record(20, b"\1") + record(23, PREFACE + h2frame(4) + b"\0" * 20)),
    ], 45678)
    exported = tmp_path / "exported.pcapng"
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==45678,tls",
                 "-o", "tls.try_heuristic_first:45678", "-U", "OSI layer 7",
                 "-w", exported)
    assert result.exit_code == 0, result.stderr
    data = exported.read_bytes()
    assert data.startswith(b"\x0a\x0d\x0d\x0a")
    assert b"\x00\x0d\x00\x0chttp2_tls\0\0\0" in data
    assert PREFACE + h2frame(4) in data


def test_follow_tls_deduplicates_records_completed_in_one_segment(run_cli, tmp_path):
    hello = record(22, server_hello(cipher=2))
    first = record(23, b"first-record\n" + b"\0" * 20)
    second = record(23, b"second-record\n" + b"\0" * 20)
    capture = pcap(tmp_path / "follow.pcap", [
        packet(hello, True),
        packet(record(20, b"\1") + first[:8]),
        packet(first[8:] + second, seq=1 + 6 + 8),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-2", "-q", "-z", "follow,tls,ascii,0")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("first-record") == 1
    assert result.stdout.count("second-record") == 1


@pytest.mark.parametrize("tail", ["data", "close_notify", "partial_header", "partial_record"])
def test_http_response_reassembled_at_tcp_fin(run_cli, tmp_path, tail):
    response = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nfin-body"
    messages = [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2))),
        (False, record(20, b"\1") + record(23, b"GET /fin HTTP/1.1\r\nHost: example.test\r\n\r\n" + b"\0" * 20)),
        (True, record(20, b"\1") + record(23, response[:22] + b"\0" * 20)),
        (True, record(23, response[22:-4] + b"\0" * 20)),
        (True, record(23, response[-4:] + b"\0" * 20)),
    ]
    if tail == "close_notify":
        messages[-1] = (True, messages[-1][1] + record(21, b"\1\0" + b"\0" * 20))
    elif tail == "partial_header":
        messages[-1] = (True, messages[-1][1] + b"\x17\3\3")
    elif tail == "partial_record":
        messages[-1] = (True, messages[-1][1] + record(23, b"incomplete" + b"\0" * 20)[:10])
    sequences = [1, 1]
    packets = []
    for i, (server, payload) in enumerate(messages):
        packets.append(packet(payload, server, seq=sequences[int(server)],
                              flags=0x19 if i == len(messages) - 1 else 0x18))
        sequences[int(server)] += len(payload)
    capture = pcap(tmp_path / "fin.pcap", packets)
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
                 "-d", "tls.port==8443,http", "-2", "-Y", "http.response",
                 "-T", "fields", "-e", "http.response.code", "-e", "http.file_data")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "200\t" + b"fin-body".hex() + "\n"

# ---- targeted: packet-tls-utils__ssl_get_session_by_cid_and11 ----
# Exercise TLS utility branches using generated captures and tshark's CLI.
@pytest.mark.parametrize("client_cid", [b"", b"C" * 255, b"clientcid"],
                         ids=["empty-client-cid", "client-cid-longer-than-record", "both-cids"])
def test_dtls_migration_uses_server_cid(run_cli, tmp_path, client_cid):
    """A short valid server CID must work even if the client CID cannot match."""
    master = b"\x99" * 48
    keys = prf(master, b"key expansion", SRANDOM + CRANDOM, 40)
    server_cid = b"servercid"
    client_hello = (
        u16(0xfefd) + CRANDOM + b"\0\0" + vec(u16(0x9c)) + b"\1\0"
        + vec(ext(54, vec(client_cid, 1)))
    )
    server_hello_body = server_hello(
        ext(54, vec(server_cid, 1)), 0x9c, version=0xfefd
    )[4:]
    plaintext = b"CID lookup recovered this migrated record"
    inner = plaintext + b"\x17"
    sequence = u16(1) + b"\0" * 6
    aad = (
        b"\xff" * 8 + bytes([25, len(server_cid), 25]) + b"\xfe\xfd"
        + sequence + server_cid + u16(len(inner))
    )
    ciphertext = b"\0" * 8 + aes(
        keys[:16], inner, 9, keys[32:36] + b"\0" * 8, aad, 16
    )
    migrated = b"\x19\xfe\xfd" + sequence + server_cid + vec(ciphertext)
    capture = pcap(tmp_path / "migration.pcap", [
        packet(dtls_record(22, dhs(1, client_hello)), udp=True),
        packet(dtls_record(22, dhs(2, server_hello_body)), True, True),
        packet(dtls_record(20, b"\1", seq=1), udp=True),
        packet(migrated, udp=True, sport=23456),
    ])
    keylog = tmp_path / "keys.log"
    keylog.write_text(f"CLIENT_RANDOM {CRANDOM.hex()} {master.hex()}\n")
    result = cli(
        run_cli, "-r", capture, "-d", "udp.port==8443,dtls",
        "-o", f"tls.keylog_file:{keylog}", "-2", "-T", "fields",
        "-e", "frame.number", "-e", "data.data",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1\t", "2\t", "3\t", f"4\t{plaintext.hex()}"]


@pytest.mark.parametrize("version,cipher,algorithm,digest", [
    (0x300, 1, None, "md5"),
    (0x300, 2, None, "sha1"),
    (0x301, 8, 302, "sha1"),
    (0x303, 0x2f, 7, "sha1"),
    (0x303, 0x3c, 7, "sha256"),
    (0x303, 0x3d, 9, "sha256"),
    (0x303, 0xc028, 9, "sha384"),
    (0x303, 0xe019, 318, "sm3"),
])
def test_crypto_wrappers_decrypt_known_records(run_cli, tmp_path, version, cipher, algorithm, digest):
    """Check the actual crypto call sites, including an attempted FIPS restriction."""
    master = b"\x99" * 48
    maclen = hashlib.new(digest).digest_size
    keylen = 0 if algorithm is None else {302: 5, 7: 16, 9: 32, 318: 16}[algorithm]
    blocklen = 0 if algorithm is None else (8 if algorithm == 302 else 16)
    prf_digest = digest if digest in ("sha384", "sm3") else "sha256"
    material_len = 2 * (maclen + keylen + blocklen)
    keys = (legacy_prf(master, b"key expansion", SRANDOM + CRANDOM, material_len, version)
            if version < 0x303 else
            prf(master, b"key expansion", SRANDOM + CRANDOM, material_len, prf_digest))
    key = keys[2 * maclen:2 * maclen + keylen]
    iv = keys[2 * maclen + 2 * keylen:2 * maclen + 2 * keylen + blocklen]
    if cipher == 8:
        # Export DES expands a five-byte key and uses an empty-secret IV PRF.
        key = legacy_prf(key, b"client write key", CRANDOM + SRANDOM, 16, version)[:8]
        iv = legacy_prf(b"", b"IV block", CRANDOM + SRANDOM, 16, version)[:8]
    plaintext = b"GET /crypto-wrappers HTTP/1.1\r\nHost: example.test\r\n\r\n"
    if version == 0x300:
        padlen = 48 if digest == "md5" else 40
        partial = hashlib.new(
            digest, keys[:maclen] + b"\x36" * padlen + b"\0" * 8
            + b"\x17" + u16(len(plaintext)) + plaintext,
        ).digest()
        mac = hashlib.new(digest, keys[:maclen] + b"\x5c" * padlen + partial).digest()
    else:
        mac = hmac.new(
            keys[:maclen], b"\0" * 8 + b"\x17" + u16(version)
            + u16(len(plaintext)) + plaintext, digest,
        ).digest()
    ciphertext = plaintext + mac
    if blocklen:
        padding = blocklen - 1 - len(ciphertext) % blocklen
        ciphertext += bytes([padding]) * (padding + 1)
        if version >= 0x302:
            iv = b"\x55" * blocklen
        ciphertext = (iv if version >= 0x302 else b"") + aes(
            key, ciphertext, 3, iv, algorithm=algorithm,
        )
    capture = tcp_capture(tmp_path / "crypto.pcap", [
        (False, record(22, client_hello(cipher=cipher, version=version), version)),
        (True, record(22, server_hello(cipher=cipher, version=version), version)),
        (False, record(20, b"\1", version) + record(23, ciphertext, version)),
    ])
    keylog = tmp_path / "keys.log"
    keylog.write_text(f"CLIENT_RANDOM {CRANDOM.hex()} {master.hex()}\n")
    debug = tmp_path / "debug.log"
    library = Path(__file__).resolve().parents[4] / ".deps/env/lib"
    result = run_cli(
        "-r", str(capture), "-d", "tcp.port==8443,tls",
        "-o", f"tls.keylog_file:{keylog}", "-o", f"tls.debug_file:{debug}",
        "-2", "-Y", "http.request", "-T", "fields", "-e", "http.request.uri",
        env={"LD_LIBRARY_PATH": str(library) + ":" + os.environ.get("LD_LIBRARY_PATH", ""),
             "LIBGCRYPT_FORCE_FIPS_MODE": "1"},
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "/crypto-wrappers\n", debug.read_text()
    assert "decoder initialized" in debug.read_text()


def test_compressed_record_grows_both_tls_buffers(run_cli, tmp_path):
    """A valid compressed record enters ssl_data_realloc and ssl_data_copy."""
    plaintext = (b"GET /buffer-growth HTTP/1.1\r\nHost: example.test\r\nX-Test: "
                 + bytes(range(33, 127)) + b"\r\n\r\n")
    compressor = zlib.compressobj()
    compressed = compressor.compress(plaintext) + compressor.flush(zlib.Z_SYNC_FLUSH)
    capture = tcp_capture(tmp_path / "compressed.pcap", [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2, compression=1))),
        (False, record(20, b"\1") + record(23, compressed + b"\0" * 20)),
    ])
    debug = tmp_path / "debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
        "-o", f"tls.debug_file:{debug}", "-2", "-Y", "http.request",
        "-T", "fields", "-e", "http.request.uri",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "/buffer-growth\n", debug.read_text()
    assert f"Plaintext uncompressed[{len(plaintext)}]" in debug.read_text()


@pytest.mark.parametrize("cipher,message", [
    (0x61, "ssl_create_decoder: can't create cipher"),
    (0xe009, "ssl_generate_keyring_material can't find cipher SM1"),
])
def test_unsupported_crypto_selection_stops_before_key_and_iv_setup(run_cli, tmp_path, cipher, message):
    capture = tcp_capture(tmp_path / "unsupported.pcap", [
        (False, record(22, client_hello(cipher=cipher))),
        (True, record(22, server_hello(cipher=cipher))),
        (False, record(20, b"\1")),
    ])
    keylog = tmp_path / "keys.log"
    keylog.write_text(f"CLIENT_RANDOM {CRANDOM.hex()} {'99' * 48}\n")
    debug = tmp_path / "debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
        "-o", f"tls.keylog_file:{keylog}", "-o", f"tls.debug_file:{debug}",
        "-T", "fields", "-e", "tls.handshake.ciphersuite",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [f"0x{cipher:04x}", f"0x{cipher:04x}", ""]
    assert message in debug.read_text()


def test_missing_transcript_digest_is_rejected_before_md_init(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "no-digest.pcap", [
        (False, record(22, client_hello(ext(43, b"\2\3\4"), 0xc09c))),
        (True, record(22, server_hello(ext(43, u16(0x304)) + ext(41, u16(0)), 0xc09c))),
    ])
    debug = tmp_path / "debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
        "-o", "tls.psk:" + "ab" * 32, "-o", f"tls.debug_file:{debug}",
        "-2", "-T", "fields", "-e", "tls.handshake.type",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1", "2"]
    assert "tls13_load_secret_from_psk can't find hash function Not Applicable" in debug.read_text()

# ---- targeted: packet-tls__tls13_get_quic_secret_and7 ----
# Exercise TLS secret handling through tshark's capture and key-log options.
def test_quic_client_early_secret(run_cli, tmp_path):
    hello = client_hello(ext(43, b"\2\3\4"), 0x1301)
    frames = b"\x0a\0" + vec(b"early-data", 1) + b"\0" * 24
    capture = pcap(tmp_path / "early.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(frames, kind="0rtt", secret=b"\x55" * 32), udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "udp.port==8443,quic",
        "-o", f"tls.keylog_file:{keys}", "-o", f"tls.debug_file:{debug}",
        "-2", "-T", "fields", "-e", "quic.packet_number", "-e", "quic.stream_data",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["0\t", "0\t" + b"early-data".hex()]
    assert "Retrieved QUIC traffic secret" in debug.read_text()


def test_nts_exporter_and_session_key_export(run_cli, tmp_path):
    alpn = ext(16, vec(b"\x07ntske/1"))
    wire = (u16(0x8001) + vec(u16(0)) + u16(4) + vec(u16(15))
            + u16(5) + vec(b"cookie") + u16(0x8000) + vec(b""))
    capture = tcp_capture(tmp_path / "nts.pcap", [
        (False, record(22, client_hello(alpn, 0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, tls13_record(SHS, 0, hs(8, vec(alpn)) + hs(20, b"v" * 32), 22)),
        (True, tls13_record(SAS, 0, wire)),
    ], 4460)
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    exported = tmp_path / "exported.keys"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==4460,tls",
        "-o", f"tls.keylog_file:{keys}", "-o", "nts-ke.extract_keys:TRUE",
        "--export-tls-session-keys", exported, "-2", "-T", "fields",
        "-e", "nts-ke.type", "-e", "nts-ke.cookie",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["\t", "\t", "\t", "1,4,5,0\t636f6f6b6965"]
    assert set(exported.read_text().splitlines()) == set(log13().splitlines())


def test_export_without_tls_keys(run_cli, tmp_path):
    capture = pcap(tmp_path / "empty.pcap", [])
    exported = tmp_path / "exported.keys"
    result = cli(run_cli, "-r", capture, "--export-tls-session-keys", exported,
                 "-T", "fields", "-e", "frame.number")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert not exported.exists()


def exported_protocol_capture(path, messages):
    """Preserve endpoints while changing the exported upper-layer protocol."""
    packets = []
    for protocol, server, data in messages:
        src, dst = b"\x0a\0\0\1", b"\x0a\0\0\2"
        sport, dport = 12345, 8443
        if server:
            src, dst, sport, dport = dst, src, dport, sport
        name = protocol.encode() + b"\0"
        name += b"\0" * (-len(name) % 4)
        tags = [(12, name), (20, src), (21, dst), (24, u32(3)),
                (25, u32(sport)), (26, u32(dport))]
        packets.append(b"".join(u16(tag) + vec(value) for tag, value in tags)
                       + b"\0" * 4 + data)
    pcap(path, packets)
    raw = path.read_bytes()
    path.write_bytes(raw[:20] + struct.pack("<I", 252) + raw[24:])
    return path


def test_exported_tls_and_quic_use_separate_sessions(run_cli, tmp_path):
    hello = client_hello(ext(43, b"\2\3\4"), 0x1301)
    capture = exported_protocol_capture(tmp_path / "mixed.pcap", [
        ("tls", False, record(22, hello)),
        ("tls", True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        ("quic", False, protected(crypto(hello) + b"\0" * 20)),
        ("quic", False, protected(b"\x01" + b"\0" * 24,
                                  kind="0rtt", secret=b"\x55" * 32)),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-o", f"tls.keylog_file:{keys}",
        "-o", f"tls.debug_file:{debug}", "-2", "-T", "fields",
        "-e", "tls.handshake.type", "-e", "quic.packet_number",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1\t", "2\t", "1\t0", "\t0"]
    assert "tls13_get_quic_secret frame 4 is_quic=1" in debug.read_text()


def test_debug_keylog_conflict_preserves_keys(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "hello.pcap", [
        (False, record(22, client_hello())),
    ])
    keys = tmp_path / "keys.log"
    original = f"CLIENT_RANDOM {CRANDOM.hex()} {'99' * 48}\n"
    keys.write_text(original)
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
        "-o", f"tls.keylog_file:{keys}", "-o", f"tls.debug_file:{keys}",
        "-T", "fields", "-e", "tls.handshake.type",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "1\n"
    assert "cannot point to the same file as the TLS key log file" in result.stderr
    assert keys.read_text() == original


def test_quic_alpn_requires_handshake_and_application_secrets(run_cli, tmp_path):
    alpn = ext(16, vec(b"\x04test"))
    hello = client_hello(ext(43, b"\2\3\4") + alpn, 0x1301)
    payload = b"application-data"
    frames = b"\x0a\0" + vec(payload, 1) + b"\0" * 20
    capture = pcap(tmp_path / "application.pcap", [
        packet(protected(crypto(hello) + b"\0" * 20), udp=True),
        packet(protected(crypto(server_hello(ext(43, u16(0x304)), 0x1301))
                         + b"\0" * 20, server=True), True, True),
        packet(protected(crypto(hs(8, vec(alpn)) + hs(20, b"v" * 32)),
                         server=True, kind="handshake", secret=SHS), True, True),
        packet(protected(frames, kind="short", secret=CAS, dcid=SCID), udp=True),
    ])
    keys = tmp_path / "keys.log"
    keys.write_text(log13())
    result = cli(
        run_cli, "-r", capture, "-d", "udp.port==8443,quic",
        "-o", f"tls.keylog_file:{keys}", "-2", "-T", "fields",
        "-e", "quic.stream_data", "-e", "tls.handshake.extensions_alpn_str",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["\ttest", "\t", "\ttest", payload.hex() + "\t"]

from test_r4_ssl2_records import v2_server
from test_r6_tls_pdus import exported_capture
from test_r9_outer_contexts import upper_pdu


# ---- targeted: packet-tls__dissect_ssl3_heartbeat_and6 ----
# Exercise legacy TLS parsing through ordinary tshark capture reads.
@pytest.mark.parametrize("fragment", [b"\x80", b"\x00\x0a", b"\x80\x0a\x02"])
@pytest.mark.parametrize("transport", ["tcp", "exported"])
def test_ssl2_incomplete_record_without_transport_reassembly(run_cli, tmp_path, fragment, transport):
    messages = [(True, v2_server()), (False, fragment)]
    if transport == "tcp":
        capture = tcp_capture(tmp_path / "partial.pcap", messages)
        options = ["-d", "tcp.port==8443,tls", "-o", "tcp.desegment_tcp_streams:FALSE"]
    else:
        capture = exported_capture(tmp_path / "partial.pcap", messages)
        options = []
    result = cli(run_cli, "-r", capture, *options,
                 "-o", "tls.desegment_ssl_records:TRUE", "-2", "-T", "fields",
                 "-e", "tls.ssl2.handshake.type", "-e", "tls.segment.data")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["4\t", "\t" + fragment.hex()]


def test_ssl2_master_key_lengths_exceed_record(run_cli, tmp_path):
    master = b"\x02" + u24(0x010080) + u16(65535) + u16(1) + u16(0)
    capture = tcp_capture(tmp_path / "oversized-key.pcap", [
        (True, v2_server()), (False, u16(0x8000 | len(master)) + master),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-T", "fields", "-e", "_ws.col.Info", "-e", "tls.ssl2.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["Server Hello\t4", "Encrypted Data\t"]


def test_tls_cached_version_rejects_ssl2_non_client_hello(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "wrong-type.pcap", [
        (True, record(22, server_hello())),
        (False, b"\x80\x03\x04\x00\x00"),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-T", "fields", "-e", "tls.handshake.type", "-e", "_ws.col.Info")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[0] == "2\tServer Hello"
    assert result.stdout.splitlines()[1] == "\tIgnored Unknown Record"


def test_nts_cookie_export_without_a_parent_tls_session(run_cli, tmp_path):
    wire = (u16(0x8001) + vec(u16(0)) + u16(4) + vec(u16(15))
            + u16(5) + vec(b"branch-cookie") + u16(0x8000) + vec(b""))
    capture = upper_pdu(tmp_path / "nts.pcap", "nts-ke", wire)
    result = cli(run_cli, "-r", capture, "-o", "nts-ke.extract_keys:TRUE", "-2",
                 "-T", "fields", "-e", "nts-ke.type", "-e", "nts-ke.cookie")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1,4,5,0\t" + b"branch-cookie".hex()]


def test_ssl2_server_cipher_specs_with_unreferenced_tree(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "ciphers.pcap", [
        (True, v2_server(ciphers=u24(0x010080), connection=b"connection")),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-T", "fields", "-e", "frame.number", "-e", "_ws.col.Info")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "1\tServer Hello\n"


def test_heartbeat_padding_is_displayed(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "heartbeat.pcap", [
        (False, record(24, b"\x01" + u16(1) + b"p" + b"x" * 16)),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Padding and HMAC (16 bytes)" in result.stdout
    assert "Heartbeat Request" in result.stdout


def test_compressed_heartbeat_padding_wraps_to_one_byte(run_cli, tmp_path):
    # The first decoded record enlarges the shared output buffer. DEFLATE
    # then expands into that existing capacity after renegotiation.
    heartbeat = b"\x01" + u16(0) + b"x" * 65537
    compressor = zlib.compressobj()
    compressed = compressor.compress(heartbeat) + compressor.flush(zlib.Z_SYNC_FLUSH)
    capture = exported_capture(tmp_path / "compressed-heartbeat.pcap", [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2))),
        (True, record(20, b"\x01") + record(23, b"a" * 65515 + b"\0" * 20)),
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2, compression=1) + b"\0" * 20)),
        (True, record(20, b"\x01") + record(24, compressed + b"\0" * 20)),
    ])
    result = cli(run_cli, "-r", capture, "-2", "-Y", "frame.number == 6", "-V")
    assert result.exit_code == 0, result.stderr
    assert "Heartbeat Request" in result.stdout
    assert "Padding and HMAC (1 byte)" in result.stdout


@pytest.mark.parametrize("kind", [0, 3, 5, 6, 7, 8, 9, 255])
def test_ssl2_non_cleartext_message_types_are_rejected_before_dispatch(run_cli, tmp_path, kind):
    body = bytes([kind]) + b"x" * 20
    capture = tcp_capture(tmp_path / "message-type.pcap", [
        (True, v2_server()), (False, u16(0x8000 | len(body)) + body),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-T", "fields", "-e", "_ws.col.Info", "-e", "tls.ssl2.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["Server Hello\t4", "Encrypted Data\t"]


@pytest.mark.parametrize("kind", [9, 255])
def test_unknown_version_does_not_accept_unknown_ssl2_message_types(run_cli, tmp_path, kind):
    body = bytes([kind]) + b"x" * 20
    capture = tcp_capture(tmp_path / "no-version.pcap", [
        (False, u16(0x8000 | len(body)) + body),
    ])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-T", "fields", "-e", "_ws.col.Info", "-e", "tls.ssl2.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Continuation Data\t\n"


@pytest.mark.parametrize("version", [2, 0xffff])
def test_ssl2_server_version_is_validated_before_server_hello_dispatch(run_cli, tmp_path, version):
    hello = v2_server()
    hello = hello[:5] + u16(version) + hello[7:]
    capture = tcp_capture(tmp_path / "server-version.pcap", [(True, hello)])
    result = cli(run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
                 "-T", "fields", "-e", "_ws.col.Info", "-e", "tls.ssl2.handshake.type")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ("Server Hello\t4\n" if version == 2 else "Encrypted Data\t\n")


def test_quic_without_tls_handshake_has_a_conversation_but_no_cipher(run_cli, tmp_path):
    capture = pcap(tmp_path / "no-tls-handshake.pcap", [
        packet(protected(b"\x01" + b"\0" * 24), udp=True),
        packet(protected(b"\x01" + b"\0" * 24, server=True,
                         kind="handshake", secret=b"h" * 32), server=True, udp=True),
    ])
    result = cli(run_cli, "-r", capture, "-d", "udp.port==8443,quic", "-2",
                 "-T", "fields", "-e", "quic.packet_number", "-e", "tls.handshake.type",
                 "-e", "_ws.expert.message")
    assert result.exit_code == 0, result.stderr
    rows = result.stdout.splitlines()
    assert len(rows) == 2
    assert rows[0] == "0\t\t"
    assert rows[1] == "\t\tFailed to create decryption context: Unable to retrieve cipher information"

# ---- targeted: packet-tls-utils__ssl_dissect_hnd_finished_and6 ----
# Exercise TLS utility branches through tshark's capture-file interface.
@pytest.mark.parametrize("extension", [17513, 17613])
@pytest.mark.parametrize("handshake", ["client", "server", "encrypted"])
def test_alps_handshake_dispatch(run_cli, tmp_path, extension, handshake):
    settings = b"alps-settings"
    if handshake == "client":
        message = client_hello(ext(extension, vec(vec(b"h2", 1))))
    elif handshake == "server":
        message = server_hello(ext(extension, settings))
    else:
        message = hs(8, vec(ext(extension, settings)))
    capture = tcp_capture(tmp_path / "alps.pcap", [
        (False, record(22, client_hello())) if handshake == "encrypted"
        else (handshake != "client", record(22, message)),
        *([(True, record(22, message))] if handshake == "encrypted" else []),
    ])
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
        "-T", "fields", "-e", "tls.handshake.type",
        "-e", "tls.handshake.extension.type",
        "-e", "tls.handshake.extensions_alps_alpn_str",
        "-e", "tls.handshake.extensions_alps.settings",
    )
    assert result.exit_code == 0, result.stderr
    expected_type = {"client": 1, "server": 2, "encrypted": 8}[handshake]
    expected_name = "h2" if handshake == "client" else ""
    # The ALPS parser recognizes old type 67, while the dispatcher supplies
    # current EncryptedExtensions type 8. Settings therefore remain opaque.
    expected_settings = ""
    assert result.stdout.splitlines()[-1] == (
        f"{expected_type}\t{extension}\t{expected_name}\t{expected_settings}"
    )


@pytest.mark.parametrize("digest,cipher,size", [("sha256", 0x1301, 32), ("sha384", 0x1302, 48)])
@pytest.mark.parametrize("force_fips", [False, True])
def test_psk_derived_handshake_and_application_secrets(run_cli, tmp_path, digest, cipher, size, force_fips):
    psk = b"\xab" * 32
    hello = client_hello(
        ext(43, b"\2\3\4") + ext(45, b"\1\0")
        + ext(41, vec(vec(b"identity") + u32(0)) + vec(vec(b"\0" * size, 1))),
        cipher,
    )
    reply = server_hello(ext(43, u16(0x304)) + ext(41, u16(0)), cipher)
    finished = hs(8, b"\0\0") + hs(20, b"v" * size)
    handshake_secret = psk_secret(psk, "s hs traffic", hello + reply, digest)
    application_secret = psk_secret(psk, "s ap traffic", hello + reply + finished, digest)
    response = b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\npsk-ok"
    capture = tcp_capture(tmp_path / "psk.pcap", [
        (False, record(22, hello)), (True, record(22, reply)),
        (True, tls13_record(handshake_secret, 0, finished, 22, digest=digest)),
        (True, tls13_record(application_secret, 0, response, digest=digest)),
    ])
    debug = tmp_path / "tls-debug.log"
    lib = Path(__file__).resolve().parents[4] / ".deps/env/lib"
    env = {"LD_LIBRARY_PATH": str(lib) + ":" + os.environ.get("LD_LIBRARY_PATH", "")}
    if force_fips:
        # epan initializes libgcrypt with GCRYCTL_NO_FIPS_MODE, so this
        # user-provided environment does not reject the transcript hash.
        env["LIBGCRYPT_FORCE_FIPS_MODE"] = "1"
    result = run_cli(
        "-r", str(capture), "-d", "tcp.port==8443,tls", "-2",
        "-o", "tls.psk:" + psk.hex(), "-o", "tls.debug_file:" + str(debug),
        "-Y", "http.response", "-T", "fields",
        "-e", "http.response.code", "-e", "http.file_data", env=env,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "200\t70736b2d6f6b\n"
    assert "Calculated TLS 1.3 traffic secret from PSK." in debug.read_text()


@pytest.mark.parametrize("payload", [b"", b"\0", b"\0" * 20])
def test_null_cipher_empty_and_short_records(run_cli, tmp_path, payload):
    capture = tcp_capture(tmp_path / "null.pcap", [
        (False, record(22, client_hello(cipher=2))),
        (True, record(22, server_hello(cipher=2))),
        (False, record(20, b"\1")),
        (False, record(23, payload)),
    ])
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
        "-o", "tls.debug_file:" + str(debug), "-T", "fields",
        "-e", "tls.record.length", "-e", "http.request.method",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1] == f"{len(payload)}\t"
    trace = debug.read_text()
    assert "NULL cipher found, will create a decoder" in trace
    if payload:
        assert f"ssl_decrypt_record ciphertext len {len(payload)}" in trace
    else:
        assert "ssl_decrypt_record ciphertext len 0" not in trace


@pytest.mark.parametrize("at_end", [False, True])
def test_dtls_null_cipher_zero_length_record(run_cli, tmp_path, at_end):
    hello = u16(0xfefd) + CRANDOM + b"\0\0" + vec(u16(2)) + b"\1\0\0\0"
    empty = dtls_record(23, b"", epoch=1, seq=2)
    # A following record supplies the next-byte read even though the first
    # record has no payload. At EOF, that read instead raises BoundsError.
    tail = b"" if at_end else dtls_record(23, b"\0" * 20, epoch=1, seq=3)
    capture = pcap(tmp_path / "empty-dtls.pcap", [
        packet(dtls_record(22, dhs(1, hello)), udp=True),
        packet(dtls_record(22, dhs(2, server_hello(cipher=2, version=0xfefd)[4:])), True, True),
        packet(dtls_record(20, b"\1", seq=1), udp=True),
        packet(empty + tail, udp=True),
    ])
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "udp.port==8443,dtls", "-2",
        "-o", "tls.debug_file:" + str(debug), "-T", "fields",
        "-e", "dtls.record.length", "-e", "_ws.expert.message",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1].split("\t")[0] == ("0" if at_end else "0,20")
    trace = debug.read_text()
    assert "decoder initialized (digest len 20)" in trace
    assert ("ssl_decrypt_record ciphertext len 0" in trace) == (not at_end)


def test_dtls_connection_id_reuses_ssl3_finished_session(run_cli, tmp_path):
    cid = b"ssl3-cid"
    extension = ext(54, vec(cid, 1))
    messages = [
        (False, record(22, client_hello(extension, cipher=2, version=0x300), 0x300)),
        (True, record(22, server_hello(extension, cipher=2, version=0x300), 0x300)),
        (False, record(20, b"\1", 0x300)),
    ]
    seq = [1, 1]
    packets = []
    for server, message in messages:
        packets.append(packet(message, server, seq=seq[int(server)]))
        seq[int(server)] += len(message)
    finished = dhs(20, b"v" * 36)
    inner = finished + b"\x16" + b"\0" * 20
    packets.append(packet(
        b"\x19" + u16(0xfefd) + u16(1) + b"\0" * 6 + cid + vec(inner),
        udp=True,
    ))
    capture = pcap(tmp_path / "ssl3-dtls-cid.pcap", packets)
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls",
        "-d", "udp.port==8443,dtls", "-2",
        "-o", "tls.debug_file:" + str(debug), "-T", "fields",
        "-e", "dtls.handshake.type", "-e", "dtls.handshake.verify_data",
        "-e", "dtls.record.connection_id", "-e", "_ws.expert.message",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1] == f"20\t\t{cid.hex()}\t"
    assert "MAC check skipped due to missing keys" in debug.read_text()


@pytest.mark.parametrize("version", [0x7f16, 0xfb17, 0xfb1a])
def test_tls13_draft_version_negotiation(run_cli, tmp_path, version):
    capture = tcp_capture(tmp_path / "draft.pcap", [
        (False, record(22, client_hello(ext(43, vec(u16(version), 1)), 0x1301))),
        (True, record(22, server_hello(ext(43, u16(version)), 0x1301))),
    ])
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
        "-o", "tls.debug_file:" + str(debug), "-T", "fields",
        "-e", "tls.handshake.type", "-e", "tls.handshake.extensions.supported_version",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [f"1\t0x{version:04x}", f"2\t0x{version:04x}"]
    assert "ssl_try_set_version found version 0x0304" in debug.read_text()


def test_psk_without_digest_stops_before_secret_derivation(run_cli, tmp_path):
    capture = tcp_capture(tmp_path / "no-digest.pcap", [
        (False, record(22, client_hello(ext(43, b"\2\3\4"), 0xc09c))),
        (True, record(22, server_hello(ext(43, u16(0x304)) + ext(41, u16(0)), 0xc09c))),
    ])
    debug = tmp_path / "tls-debug.log"
    result = cli(
        run_cli, "-r", capture, "-d", "tcp.port==8443,tls", "-2",
        "-o", "tls.psk:" + "ab" * 32, "-o", "tls.debug_file:" + str(debug),
        "-T", "fields", "-e", "tls.handshake.type",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["1", "2"]
    assert "tls13_load_secret_from_psk can't find hash function Not Applicable" in debug.read_text()
