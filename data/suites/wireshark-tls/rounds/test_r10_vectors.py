"""Nested vector parsers must respect their extension's declared boundary."""
import pytest
from test_r1_wire import *


def test_token_binding_fixed_fields_cross_empty_extension_boundary(run_cli, tmp_path):
    # Bytes from the following extension are captured, but do not belong to
    # TokenBindingParameters. Reading its two fixed fields passes its end.
    cap = tcp_capture(tmp_path/'token-binding.pcap', [
        (False,record(22,client_hello(ext(24,b'')+ext(15,b'\1'))))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Vector offset is past buffer end offset (49 > 47)' in r.stdout
    assert 'Mode: Peer allowed to send requests (1)' in r.stdout


@pytest.mark.parametrize('kind', [13, 12])
def test_missing_digitally_signed_signature_length(run_cli, tmp_path, kind):
    # TLS 1.2 uses SignatureAndHashAlgorithm followed by a uint16 length.
    parameters = vec(b'p')+vec(b'g')+vec(b'y') if kind == 12 else b''
    cipher = 0x33 if kind == 12 else 0x2f
    cap = tcp_capture(tmp_path/'signature.pcap', [
        (False,record(22,client_hello(cipher=cipher))),
        (True,record(22,server_hello(cipher=cipher)+hs(12 if kind == 12 else 15,
                parameters+u16(0x0401)+b'\0')))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Signature Algorithm: rsa_pkcs1_sha256 (0x0401)' in r.stdout
    assert 'No more room for vector of length 2' in r.stdout


def test_imsi_known_but_response_location_has_no_reference_id(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'location.pcap', [
        (False,PREFACE+h2frame(1,b'\x82\x86'+header(4,'/imsi-001010123456789'),5,1)),
        (True,h2frame(1,b'\x88'+header('location','/unmapped'),5,1))],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-o', 'http2.3gpp_session:TRUE',
            '-2', '-T', 'fields', '-e', 'http2.headers.location', '-e', 'http2.headers.path')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t/imsi-001010123456789','/unmapped\t']
