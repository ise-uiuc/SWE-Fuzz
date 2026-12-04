"""Deterministic wire fixtures, built without packet-generation dependencies."""
import ctypes
import hashlib
import hmac
import os
from pathlib import Path
import struct


def cli(run_cli, *args):
    lib = Path(__file__).resolve().parents[4] / '.deps/env/lib'
    return run_cli(*args, env={'LD_LIBRARY_PATH': str(lib) + ':' + os.environ.get('LD_LIBRARY_PATH', '')})


def u16(n):
    return struct.pack('!H', n)


def u24(n):
    return n.to_bytes(3, 'big')


def u32(n):
    return struct.pack('!I', n)


def vec(b, n=2):
    return len(b).to_bytes(n, 'big') + b


def checksum(b):
    b += b'\0' * (len(b) % 2)
    n = sum(struct.unpack('!%dH' % (len(b)//2), b))
    while n >> 16:
        n = (n & 65535) + (n >> 16)
    return (~n) & 65535


def packet(data, server=False, udp=False, seq=1, sport=12345, dport=8443, flags=0x18):
    a, b = b'\x0a\0\0\x01', b'\x0a\0\0\x02'
    if server:
        a, b, sport, dport = b, a, dport, sport
    proto = 17 if udp else 6
    if udp:
        transport = struct.pack('!HHHH', sport, dport, len(data)+8, 0)
    else:
        transport = struct.pack('!HHIIBBHHH', sport, dport, seq, 1, 0x50, flags, 65535, 0, 0)
        pseudo = a+b+bytes([0, proto])+u16(len(transport)+len(data))
        transport = transport[:16] + u16(checksum(pseudo+transport+data)) + transport[18:]
    ip = struct.pack('!BBHHHBBH', 0x45, 0, 20+len(transport)+len(data), 1, 0, 64, proto, 0)+a+b
    ip = ip[:10] + u16(checksum(ip)) + ip[12:]
    return bytes.fromhex('00112233445566778899aabb0800')+ip+transport+data


def pcap(path, packets):
    out = struct.pack('<IHHIIII', 0xa1b2c3d4, 2, 4, 0, 0, 262144, 1)
    for i, p in enumerate(packets):
        out += struct.pack('<IIII', 1700000000+i, 0, len(p), len(p))+p
    path.write_bytes(out)
    return path


def tcp_capture(path, messages, port=8443):
    seq = [1, 1]
    packets = []
    for server, data in messages:
        packets.append(packet(data, server, seq=seq[int(server)], dport=port))
        seq[int(server)] += len(data)
    return pcap(path, packets)


def record(kind, data, version=0x303):
    return bytes([kind])+u16(version)+vec(data)


def hs(kind, data):
    return bytes([kind])+vec(data, 3)


def ext(kind, data):
    return u16(kind)+vec(data)


CRANDOM = bytes(range(32))
SRANDOM = bytes(range(32, 64))


def client_hello(extensions=b'', cipher=0x2f, version=0x303, sid=b''):
    return hs(1, u16(version)+CRANDOM+vec(sid, 1)+vec(u16(cipher))+b'\x01\x00'+vec(extensions))


def server_hello(extensions=b'', cipher=0x2f, version=0x303, random=SRANDOM, compression=0, sid=b''):
    return hs(2, u16(version)+random+vec(sid, 1)+u16(cipher)+bytes([compression])+vec(extensions))


def h2frame(kind, body=b'', flags=0, stream=0):
    return u24(len(body))+bytes([kind, flags])+u32(stream)+body


PREFACE = b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'


def header(name, value, indexed=False):
    if isinstance(name, int):
        return (bytes([name]) if name < 15 else bytes([15, name-15]))+vec(value.encode(), 1)
    return bytes([0x40 if indexed else 0])+vec(name.encode(), 1)+vec(value.encode(), 1)


def expand(secret, info, length, digest='sha256'):
    out, block = b'', b''
    for i in range(1, (length+hashlib.new(digest).digest_size-1)//hashlib.new(digest).digest_size+1):
        block = hmac.new(secret, block+info+bytes([i]), digest).digest()
        out += block
    return out[:length]


def label(secret, name, length, digest='sha256', context=b''):
    return expand(secret, u16(length)+vec(b'tls13 '+name.encode(), 1)+vec(context, 1), length, digest)


def aes(key, data, mode=1, iv=b'', aad=b'', taglen=0, algorithm=None):
    """libgcrypt AES: ECB=1, CBC=3, GCM=9, CCM=8."""
    lib = ctypes.CDLL('libgcrypt.so.20')
    lib.gcry_check_version.restype = ctypes.c_char_p
    lib.gcry_check_version(None)
    handle = ctypes.c_void_p()
    algo = algorithm or {16: 7, 24: 8, 32: 9}[len(key)]
    assert lib.gcry_cipher_open(ctypes.byref(handle), algo, mode, 0) == 0
    try:
        assert lib.gcry_cipher_setkey(handle, key, len(key)) == 0
        if iv:
            assert lib.gcry_cipher_setiv(handle, iv, len(iv)) == 0
        if mode==8:
            lengths=(ctypes.c_uint64*3)(len(data),len(aad),taglen)
            assert lib.gcry_cipher_ctl(handle,69,lengths,ctypes.sizeof(lengths))==0
        if aad:
            assert lib.gcry_cipher_authenticate(handle, aad, len(aad)) == 0
        out = ctypes.create_string_buffer(len(data))
        assert lib.gcry_cipher_encrypt(handle, out, len(data), data, len(data)) == 0
        result = out.raw
        if taglen:
            tag = ctypes.create_string_buffer(taglen)
            assert lib.gcry_cipher_gettag(handle, tag, taglen) == 0
            result += tag.raw
        return result
    finally:
        lib.gcry_cipher_close(handle)


def qvar(n, size=None):
    size = size or next(k for k in (1,2,4,8) if n < 1 << (8*k-2))
    return (n | {1:0,2:1<<14,4:2<<30,8:3<<62}[size]).to_bytes(size,'big')


def tls13_record(secret, seq, data, kind=23, padding=0, digest='sha256'):
    key=label(secret,'key',16 if digest=='sha256' else 32,digest)
    iv=label(secret,'iv',12,digest)
    nonce=(int.from_bytes(iv,'big')^seq).to_bytes(12,'big')
    clear=data+bytes([kind])+b'\0'*padding
    hdr=b'\x17\x03\x03'+u16(len(clear)+16)
    return hdr+aes(key,clear,9,nonce,hdr,16)


def pcapng(path, packets, secrets=b''):
    def block(kind,data):
        data+=b'\0'*((-len(data))%4)
        return struct.pack('<II',kind,len(data)+12)+data+struct.pack('<I',len(data)+12)
    out=block(0x0a0d0d0a,struct.pack('<IHHq',0x1a2b3c4d,1,0,-1))
    out+=block(1,struct.pack('<HHI',1,0,262144))
    if secrets:
        out+=block(10,struct.pack('<II',0x544c534b,len(secrets))+secrets)
    for i,p in enumerate(packets):
        ts=(1700000000+i)*1000000
        out+=block(6,struct.pack('<IIIII',0,ts>>32,ts&0xffffffff,len(p),len(p))+p)
    path.write_bytes(out)
    return path
