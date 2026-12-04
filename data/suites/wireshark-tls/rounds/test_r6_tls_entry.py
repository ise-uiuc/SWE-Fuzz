import pytest
from test_r1_wire import *


@pytest.mark.parametrize('version', [0x300,0x301,0x302,0x303,0x101])
def test_tls_heuristic_versions_on_unassigned_port(run_cli, tmp_path, version):
    cap = tcp_capture(tmp_path/'heuristic.pcap', [(False,record(22,client_hello(version=version),version))], 45678)
    r = cli(run_cli, '-r', cap, '--enable-heuristic', 'tls_tcp', '-2', '-T', 'fields',
        '-e', 'tls.handshake.type', '-e', 'tls.handshake.version', '-e', 'tcp.dstport')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == f'1\t0x{version:04x}\t45678'


@pytest.mark.parametrize('data', [
    b'\x16\3', record(21,b'\1\0'), record(22,b'\0'*8,0x305),
    record(22,b''), b'\x16\3\3'+u16(18432)+b'x',
    b'\x16\3\3'+u16(65535)+b'x',
])
def test_tls_heuristic_rejects_impossible_headers(run_cli, tmp_path, data):
    cap = tcp_capture(tmp_path/'rejected.pcap', [(False,data)], 45678)
    r = cli(run_cli, '-r', cap, '--enable-heuristic', 'tls_tcp', '-T', 'fields',
        '-e', 'tls.record.content_type', '-e', 'tcp.dstport')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == '\t45678'


@pytest.mark.parametrize('case', ['valid','session','first_byte','message_type','empty_ciphers','odd_ciphers','bad_session','bad_challenge'])
def test_ssl2_compatible_hello_heuristic(run_cli, tmp_path, case):
    sid = b's'*16 if case == 'session' else b''
    data = b'\1'+u16(0x301)+u16(3)+u16(len(sid))+u16(32)+u24(0x010080)+sid+b'c'*32
    wire = bytearray(u16(0x8000|len(data))+data)
    if case == 'first_byte': wire[0] = 0x81
    elif case == 'message_type': wire[2] = 4
    elif case == 'empty_ciphers': wire[5:7] = u16(0)
    elif case == 'odd_ciphers': wire[5:7] = u16(4)
    elif case == 'bad_session': wire[7:9] = u16(1)
    elif case == 'bad_challenge': wire[9:11] = u16(31)
    cap = tcp_capture(tmp_path/'compatible.pcap', [(False,bytes(wire))], 45678)
    r = cli(run_cli, '-r', cap, '--enable-heuristic', 'tls_tcp', '-2', '-T', 'fields',
        '-e', 'tls.handshake.version', '-e', 'tcp.dstport')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == ('0x0301\t45678' if case in ('valid','session') else '\t45678')


@pytest.mark.parametrize('compression', [0,1])
def test_keylog_dsb_crlf_blank_and_final_unterminated_line(run_cli, tmp_path, compression):
    # A zero-length NULL/SHA record still carries its MAC, and a compressed
    # zero-length record exercises DEFLATE without advancing the inflater.
    app = b'GET /after-empty HTTP/1.1\r\nHost: example.test\r\n\r\n'
    if compression:
        import zlib
        z = zlib.compressobj()
        wire = z.compress(app)+z.flush(zlib.Z_SYNC_FLUSH)
    else:
        wire = app
    packets = [packet(record(22,client_hello(cipher=2))),
        packet(record(22,server_hello(cipher=2,compression=compression)),True),
        packet(record(20,b'\1')+record(23,b'\0'*20)+record(23,wire+b'\0'*20),seq=1+len(record(22,client_hello(cipher=2))))]
    secrets = b'\r\n\n# comment\r\ninvalid\r\nCLIENT_RANDOM '+CRANDOM.hex().encode()+b' '+b'99'*48
    cap = pcapng(tmp_path/'secrets.pcapng', packets, secrets)
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.debug_file:'+str(debug),
        '-o', 'tls.ignore_ssl_mac_failed:TRUE', '-2', '-q', '-z', 'follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    assert 'GET /after-empty HTTP/1.1' in r.stdout
    assert 'unrecognized line' in debug.read_text()
    assert 'matched client_random' in debug.read_text()


@pytest.mark.parametrize('server', [False,True])
def test_heartbeat_after_cipher_activation_is_encrypted(run_cli, tmp_path, server):
    cap = tcp_capture(tmp_path/'encrypted.pcap', [(False,record(22,client_hello())),
        (True,record(22,server_hello())), (server,record(20,b'\1')+record(24,b'\1\xff\xff'+b'x'*29))])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n')
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys), '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Record Layer: Encrypted Heartbeat' in r.stdout
    assert 'Encrypted Heartbeat Message' in r.stdout
