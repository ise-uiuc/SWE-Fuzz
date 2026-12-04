"""CID lookup for migrated DTLS server records and multiple sessions."""
import pytest
from test_r1_wire import *
from test_r1_decryption import prf
from test_r1_reassembly import dtls_record, dhs


@pytest.mark.parametrize('other_session',[False,True])
@pytest.mark.parametrize('server_cid',[b'',b'servercid'])
def test_dtls_server_migration_matches_client_connection_id(run_cli,tmp_path,other_session,server_cid):
    master = b'\x99'*48
    kb = prf(master,b'key expansion',SRANDOM+CRANDOM,40)
    client_cid = b'clientcid'
    ch = u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0x9c))+b'\1\0'+vec(ext(54,vec(client_cid,1)))
    sh = server_hello(ext(54,vec(server_cid,1)),0x9c,0xfefd)[4:]
    packets = []
    if other_session:
        wrong = ch.replace(client_cid,b'other-cid')
        packets = [packet(dtls_record(22,dhs(1,wrong)),udp=True,sport=11111),
            packet(dtls_record(22,dhs(2,server_hello(ext(54,vec(b'other-srv',1)),0x9c,0xfefd)[4:])),True,True,sport=11111)]
    packets += [packet(dtls_record(22,dhs(1,ch)),udp=True),packet(dtls_record(22,dhs(2,sh)),True,True),
        packet(dtls_record(20,b'\1',seq=1),True,True)]
    app = b'migrated server data'
    clear = app+b'\x17'
    seq = u16(1)+b'\0'*6
    aad = b'\xff'*8+bytes([25,len(client_cid),25])+b'\xfe\xfd'+seq+client_cid+u16(len(clear))
    encrypted = b'\0'*8+aes(kb[16:32],clear,9,kb[36:40]+b'\0'*8,aad,16)
    wire = b'\x19\xfe\xfd'+seq+client_cid+vec(encrypted)
    packets.append(packet(wire,True,True,sport=23456))
    cap = pcap(tmp_path/'migration.pcap',packets)
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(keys),'-2',
        '-Y','data','-T','fields','-e','data.data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip() == app.hex()
