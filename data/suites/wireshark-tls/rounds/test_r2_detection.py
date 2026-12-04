import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, DCID, CCID


@pytest.mark.parametrize('case', ['initial', 'small', 'short', 'unknown_version', 'dcid_long', 'dcid_truncated', 'scid_long'])
def test_quic_udp_heuristic(run_cli, tmp_path, case):
    valid = protected(crypto(client_hello(ext(43,b'\x02\x03\x04'),0x1301))+b'\0'*20)
    data = {
        'initial': valid,
        'small': b'\xc0'+b'\0'*8,
        'short': b'\x40'+b'\0'*40,
        'unknown_version': b'\xc0'+u32(0x12345678)+b'\0'*40,
        'dcid_long': b'\xc0'+u32(1)+b'\x15'+b'\0'*40,
        'dcid_truncated': b'\xc0'+u32(1)+b'\x14'+b'\0'*7,
        'scid_long': b'\xc0'+u32(1)+vec(DCID,1)+b'\x15'+b'\0'*40,
    }[case]
    cap=pcap(tmp_path/'heuristic.pcap',[packet(data,udp=True,dport=45678)])
    r=cli(run_cli,'-r',cap,'--enable-heuristic','quic','-T','fields','-e','quic.version','-e','tls.handshake.type','-e','udp.dstport')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip('\n') == ('0x00000001\t1\t45678' if case=='initial' else '\t\t45678')


@pytest.mark.parametrize('ipv6', [False, True])
def test_tls_sni_resolves_server_address(run_cli,tmp_path,ipv6):
    data=record(22,client_hello(ext(0,vec(b'\0'+vec(b'wire.example')))))
    p=packet(data)
    if ipv6:
        # IPv6 pseudo-header checksums are immaterial unless checksum verification is enabled.
        a=bytes.fromhex('20010db8000000000000000000000001')
        b=bytes.fromhex('20010db8000000000000000000000002')
        tcp=p[34:]
        p=p[:12]+b'\x86\xdd'+u32(0x60000000)+u16(len(tcp))+b'\x06\x40'+a+b+tcp
    cap=pcap(tmp_path/'sni.pcap',[p])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','nameres.handshake_sni_addr_resolution:TRUE',
          '-o','nameres.use_external_name_resolver:FALSE','-o','nameres.network_name:TRUE','-2','-T','fields','-e','_ws.col.Destination','-e','tls.handshake.extensions_server_name')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip()=='wire.example\twire.example'


@pytest.mark.parametrize('printable', [b'GET / HTTP/1.1\r\n\r\n',b'ABCD\0\0'])
def test_tls_decode_as_rejects_cleartext(run_cli,tmp_path,printable):
    cap=tcp_capture(tmp_path/'clear.pcap',[(False,printable)])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-T','fields','-e','tls.record.content_type','-e','tcp.dstport')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip('\n')=='\t8443'
