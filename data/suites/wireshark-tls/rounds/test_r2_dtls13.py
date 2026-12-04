import pytest
from test_r1_wire import *
from test_r1_decryption import SHS
from test_r1_reassembly import dtls_record,dhs


def hkdf_label(secret,name,n,digest='sha256',prefix=b'dtls13'):
    return expand(secret,u16(n)+vec(prefix+name.encode(),1)+b'\0',n,digest)


@pytest.mark.parametrize('cipher',[0x1301,0x1302,0x1303,0x1304,0x1305])
@pytest.mark.parametrize('cid',[b'',b'servercid'])
def test_dtls13_unified_header_decryption(run_cli,tmp_path,cipher,cid):
    digest='sha384' if cipher==0x1302 else 'sha256'
    secret=b'\x22'*(48 if cipher==0x1302 else 32)
    keylen=32 if cipher in (0x1302,0x1303) else 16
    taglen=8 if cipher==0x1305 else 16
    mode=10 if cipher==0x1303 else 8 if cipher in (0x1304,0x1305) else 9
    algo=316 if cipher==0x1303 else None
    key=hkdf_label(secret,'key',keylen,digest)
    iv=hkdf_label(secret,'iv',12,digest)
    sn=hkdf_label(secret,'sn',keylen,digest)
    ch=u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(cipher))+b'\x01\0'+vec(ext(43,b'\x02\xfe\xfc')+ext(54,vec(cid,1)))
    sh=server_hello(ext(43,u16(0xfefc))+ext(54,vec(cid,1)),cipher,version=0xfefd)[4:]
    app=b'DTLS13 authenticated plaintext'
    packets=[packet(dtls_record(22,dhs(1,ch)),udp=True),packet(dtls_record(22,dhs(2,sh)),True,True)]
    # AAD contains the unmasked sequence suffix and optional record length.
    for seq,width,length_present in [(0,2,True),(1,2,False)]:
        clear=app+b'\x17'+b'\0'*4
        flags=0x22+(0x10 if cid else 0)+(8 if width==2 else 0)+(4 if length_present else 0)
        hdr=bytes([flags])+cid+seq.to_bytes(width,'big')+(u16(len(clear)+taglen) if length_present else b'')
        nonce=(int.from_bytes(iv,'big')^seq).to_bytes(12,'big')
        encrypted=aes(key,clear,mode,nonce,hdr,taglen,algorithm=algo)
        mask=aes(sn,b'\0'*16,4,encrypted[:16],algorithm=316) if cipher==0x1303 else aes(sn,encrypted[:16])
        masked=bytearray(hdr)
        for i in range(width): masked[1+len(cid)+i]^=mask[i]
        packets.append(packet(bytes(masked)+encrypted,True,True))
    cap=pcap(tmp_path/'dtls13.pcap',packets)
    keys=tmp_path/'keys';keys.write_text('SERVER_HANDSHAKE_TRAFFIC_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\n')
    debug=tmp_path/'debug'
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(keys),'-o','tls.debug_file:'+str(debug),
        '-2','-T','fields','-e','data.data')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['','',app.hex(),app.hex()],debug.read_text()[-5000:]
