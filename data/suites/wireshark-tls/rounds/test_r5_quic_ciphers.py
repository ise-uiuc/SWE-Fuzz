import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, CCID, SCID


@pytest.mark.parametrize('cipher,digest,message', [
    (0x2f, 'sha1', 'Decryption (authenticate) failed: Invalid cipher mode'),
    (5, 'sha1', 'Unsupported cipher algorithm'),
    (9, 'sha1', 'Unsupported cipher algorithm'),
    (2, 'sha1', 'Unable to retrieve cipher information'),
    (0xc6, 'sha256', 'Unable to retrieve cipher information'),
    (0xdead, 'sha256', 'Unable to retrieve cipher information'),
])
def test_quic_rejects_negotiated_cipher(run_cli, tmp_path, cipher, digest, message):
    hello = client_hello(ext(43,b'\2\3\4'),cipher)
    sh = server_hello(ext(43,u16(0x304)),cipher)
    secret = b'\x44'*hashlib.new(digest).digest_size
    # Packet-number protection still uses AES for the non-AEAD AES suite.
    # The payload is deliberately unauthenticated: CBC must reject AAD first.
    hdr = b'\xe1'+u32(1)+vec(CCID,1)+vec(SCID,1)+qvar(50)
    offset = len(hdr)
    data = bytearray(hdr+b'\0\0'+b'\xaa'*48)
    if cipher == 0x2f:
        mask = aes(label(secret,'quic hp',16,digest),bytes(data[offset+4:offset+20]))
        data[0] ^= mask[0]&0x0f
        data[offset] ^= mask[1]
        data[offset+1] ^= mask[2]
    cap = pcap(tmp_path/'cipher.pcap', [
        packet(protected(crypto(hello)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(bytes(data),True,True)])
    keys = tmp_path/'keys.log'
    keys.write_text('SERVER_HANDSHAKE_TRAFFIC_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\n')
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code == 0, r.stderr
    assert message in r.stdout
