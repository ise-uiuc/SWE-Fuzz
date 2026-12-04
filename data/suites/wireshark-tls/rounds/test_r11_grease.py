"""RFC 8701 requires both low nibbles and both bytes to match."""
import pytest
from test_r1_wire import *


@pytest.mark.parametrize('value,is_grease', [(0x1a1a,True),(0x1a2a,False),(0x1a1b,False)])
def test_grease_requires_equal_bytes_in_all_fingerprint_lists(run_cli, tmp_path, value, is_grease):
    extensions = ext(13,vec(u16(value)))+ext(10,vec(u16(value)))
    extensions += ext(43,vec(u16(0x304)+u16(value),1))+ext(value,b'')
    cap = tcp_capture(tmp_path/'grease.pcap',[(False,record(22,client_hello(extensions,value)))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-T','fields',
            '-e','tls.handshake.ja3_full','-e','tls.handshake.ja3')
    assert r.exit_code == 0, r.stderr
    cipher = '' if is_grease else str(value)
    extension_list = '13-10-43'+('' if is_grease else '-'+str(value))
    fingerprint = '771,'+cipher+','+extension_list+','+cipher+','
    assert r.stdout.splitlines() == [fingerprint+'\t'+hashlib.md5(fingerprint.encode()).hexdigest()]
