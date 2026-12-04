import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response

# RFC 7541 Appendix B: the fixed HPACK Huffman alphabet.
HUFFMAN = [
    (0x00001ff8, 13), (0x007fffd8, 23), (0x0fffffe2, 28), (0x0fffffe3, 28), (0x0fffffe4, 28), (0x0fffffe5, 28), (0x0fffffe6, 28), (0x0fffffe7, 28),
    (0x0fffffe8, 28), (0x00ffffea, 24), (0x3ffffffc, 30), (0x0fffffe9, 28), (0x0fffffea, 28), (0x3ffffffd, 30), (0x0fffffeb, 28), (0x0fffffec, 28),
    (0x0fffffed, 28), (0x0fffffee, 28), (0x0fffffef, 28), (0x0ffffff0, 28), (0x0ffffff1, 28), (0x0ffffff2, 28), (0x3ffffffe, 30), (0x0ffffff3, 28),
    (0x0ffffff4, 28), (0x0ffffff5, 28), (0x0ffffff6, 28), (0x0ffffff7, 28), (0x0ffffff8, 28), (0x0ffffff9, 28), (0x0ffffffa, 28), (0x0ffffffb, 28),
    (0x00000014, 6), (0x000003f8, 10), (0x000003f9, 10), (0x00000ffa, 12), (0x00001ff9, 13), (0x00000015, 6), (0x000000f8, 8), (0x000007fa, 11),
    (0x000003fa, 10), (0x000003fb, 10), (0x000000f9, 8), (0x000007fb, 11), (0x000000fa, 8), (0x00000016, 6), (0x00000017, 6), (0x00000018, 6),
    (0x00000000, 5), (0x00000001, 5), (0x00000002, 5), (0x00000019, 6), (0x0000001a, 6), (0x0000001b, 6), (0x0000001c, 6), (0x0000001d, 6),
    (0x0000001e, 6), (0x0000001f, 6), (0x0000005c, 7), (0x000000fb, 8), (0x00007ffc, 15), (0x00000020, 6), (0x00000ffb, 12), (0x000003fc, 10),
    (0x00001ffa, 13), (0x00000021, 6), (0x0000005d, 7), (0x0000005e, 7), (0x0000005f, 7), (0x00000060, 7), (0x00000061, 7), (0x00000062, 7),
    (0x00000063, 7), (0x00000064, 7), (0x00000065, 7), (0x00000066, 7), (0x00000067, 7), (0x00000068, 7), (0x00000069, 7), (0x0000006a, 7),
    (0x0000006b, 7), (0x0000006c, 7), (0x0000006d, 7), (0x0000006e, 7), (0x0000006f, 7), (0x00000070, 7), (0x00000071, 7), (0x00000072, 7),
    (0x000000fc, 8), (0x00000073, 7), (0x000000fd, 8), (0x00001ffb, 13), (0x0007fff0, 19), (0x00001ffc, 13), (0x00003ffc, 14), (0x00000022, 6),
    (0x00007ffd, 15), (0x00000003, 5), (0x00000023, 6), (0x00000004, 5), (0x00000024, 6), (0x00000005, 5), (0x00000025, 6), (0x00000026, 6),
    (0x00000027, 6), (0x00000006, 5), (0x00000074, 7), (0x00000075, 7), (0x00000028, 6), (0x00000029, 6), (0x0000002a, 6), (0x00000007, 5),
    (0x0000002b, 6), (0x00000076, 7), (0x0000002c, 6), (0x00000008, 5), (0x00000009, 5), (0x0000002d, 6), (0x00000077, 7), (0x00000078, 7),
    (0x00000079, 7), (0x0000007a, 7), (0x0000007b, 7), (0x00007ffe, 15), (0x000007fc, 11), (0x00003ffd, 14), (0x00001ffd, 13), (0x0ffffffc, 28),
    (0x000fffe6, 20), (0x003fffd2, 22), (0x000fffe7, 20), (0x000fffe8, 20), (0x003fffd3, 22), (0x003fffd4, 22), (0x003fffd5, 22), (0x007fffd9, 23),
    (0x003fffd6, 22), (0x007fffda, 23), (0x007fffdb, 23), (0x007fffdc, 23), (0x007fffdd, 23), (0x007fffde, 23), (0x00ffffeb, 24), (0x007fffdf, 23),
    (0x00ffffec, 24), (0x00ffffed, 24), (0x003fffd7, 22), (0x007fffe0, 23), (0x00ffffee, 24), (0x007fffe1, 23), (0x007fffe2, 23), (0x007fffe3, 23),
    (0x007fffe4, 23), (0x001fffdc, 21), (0x003fffd8, 22), (0x007fffe5, 23), (0x003fffd9, 22), (0x007fffe6, 23), (0x007fffe7, 23), (0x00ffffef, 24),
    (0x003fffda, 22), (0x001fffdd, 21), (0x000fffe9, 20), (0x003fffdb, 22), (0x003fffdc, 22), (0x007fffe8, 23), (0x007fffe9, 23), (0x001fffde, 21),
    (0x007fffea, 23), (0x003fffdd, 22), (0x003fffde, 22), (0x00fffff0, 24), (0x001fffdf, 21), (0x003fffdf, 22), (0x007fffeb, 23), (0x007fffec, 23),
    (0x001fffe0, 21), (0x001fffe1, 21), (0x003fffe0, 22), (0x001fffe2, 21), (0x007fffed, 23), (0x003fffe1, 22), (0x007fffee, 23), (0x007fffef, 23),
    (0x000fffea, 20), (0x003fffe2, 22), (0x003fffe3, 22), (0x003fffe4, 22), (0x007ffff0, 23), (0x003fffe5, 22), (0x003fffe6, 22), (0x007ffff1, 23),
    (0x03ffffe0, 26), (0x03ffffe1, 26), (0x000fffeb, 20), (0x0007fff1, 19), (0x003fffe7, 22), (0x007ffff2, 23), (0x003fffe8, 22), (0x01ffffec, 25),
    (0x03ffffe2, 26), (0x03ffffe3, 26), (0x03ffffe4, 26), (0x07ffffde, 27), (0x07ffffdf, 27), (0x03ffffe5, 26), (0x00fffff1, 24), (0x01ffffed, 25),
    (0x0007fff2, 19), (0x001fffe3, 21), (0x03ffffe6, 26), (0x07ffffe0, 27), (0x07ffffe1, 27), (0x03ffffe7, 26), (0x07ffffe2, 27), (0x00fffff2, 24),
    (0x001fffe4, 21), (0x001fffe5, 21), (0x03ffffe8, 26), (0x03ffffe9, 26), (0x0ffffffd, 28), (0x07ffffe3, 27), (0x07ffffe4, 27), (0x07ffffe5, 27),
    (0x000fffec, 20), (0x00fffff3, 24), (0x000fffed, 20), (0x001fffe6, 21), (0x003fffe9, 22), (0x001fffe7, 21), (0x001fffe8, 21), (0x007ffff3, 23),
    (0x003fffea, 22), (0x003fffeb, 22), (0x01ffffee, 25), (0x01ffffef, 25), (0x00fffff4, 24), (0x00fffff5, 24), (0x03ffffea, 26), (0x007ffff4, 23),
    (0x03ffffeb, 26), (0x07ffffe6, 27), (0x03ffffec, 26), (0x03ffffed, 26), (0x07ffffe7, 27), (0x07ffffe8, 27), (0x07ffffe9, 27), (0x07ffffea, 27),
    (0x07ffffeb, 27), (0x0ffffffe, 28), (0x07ffffec, 27), (0x07ffffed, 27), (0x07ffffee, 27), (0x07ffffef, 27), (0x07fffff0, 27), (0x03ffffee, 26),
    (0x3fffffff, 30),
]


def huffman(data):
    bits = ''.join(format(HUFFMAN[c][0], f'0{HUFFMAN[c][1]}b') for c in data)
    bits += '1' * (-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits) // 8, 'big') if bits else b''


def unhuffman(data):
    codes = {format(c, f'0{n}b'): i for i, (c, n) in enumerate(HUFFMAN)}
    result = bytearray()
    current = ''
    for byte in data:
        for bit in format(byte, '08b'):
            current += bit
            if current in codes:
                value = codes[current]
                assert value != 256
                result.append(value)
                current = ''
    assert len(current) <= 7 and set(current) <= {'1'}
    return bytes(result)


def integer(n, prefix=7, mask=0):
    limit = (1 << prefix) - 1
    if n < limit:
        return bytes([mask | n])
    result = bytearray([mask | limit])
    n -= limit
    while n >= 128:
        result.append((n & 127) | 128)
        n >>= 7
    result.append(n)
    return bytes(result)


def string(data, compressed=False):
    if isinstance(data, str):
        data = data.encode()
    if compressed:
        data = huffman(data)
    return integer(len(data), mask=128 if compressed else 0) + data


def literal(name, value, compressed=False):
    return b'\x00' + string(name, compressed) + string(value, compressed)


def frame(kind, flags, stream, payload=b''):
    return len(payload).to_bytes(3, 'big') + bytes([kind, flags]) + struct.pack('!I', stream) + payload


STATIC_NAMES = ['', ':authority', ':method', ':method', ':path', ':path', ':scheme', ':scheme', ':status', ':status', ':status', ':status', ':status', ':status', ':status', 'accept-charset', 'accept-encoding', 'accept-language', 'accept-ranges', 'accept', 'access-control-allow-origin', 'age', 'allow', 'authorization', 'cache-control', 'content-disposition', 'content-encoding', 'content-language', 'content-length', 'content-location', 'content-range', 'content-type', 'cookie', 'date', 'etag', 'expect', 'expires', 'from', 'host', 'if-match', 'if-modified-since', 'if-none-match', 'if-range', 'if-unmodified-since', 'last-modified', 'link', 'location', 'max-forwards', 'proxy-authenticate', 'proxy-authorization', 'range', 'referer', 'refresh', 'retry-after', 'server', 'set-cookie', 'strict-transport-security', 'transfer-encoding', 'user-agent', 'vary', 'via', 'www-authenticate']
STATIC_VALUES = {2: 'GET', 3: 'POST', 4: '/', 5: '/index.html', 6: 'http', 7: 'https', 8: '200', 9: '204', 10: '206', 11: '304', 12: '400', 13: '404', 14: '500', 16: 'gzip, deflate'}


class H2:
    def __init__(self, nginx):
        self.s = nginx.connect()
        self.f = self.s.makefile('rb')
        self.dynamic = []
        self.s.sendall(b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n' + frame(4, 0, 0))

    def close(self):
        self.f.close()
        self.s.close()

    def send(self, data):
        self.s.sendall(data)

    def read(self):
        header = self.f.read(9)
        assert len(header) == 9, 'HTTP/2 connection closed'
        size = int.from_bytes(header[:3], 'big')
        payload = self.f.read(size)
        assert len(payload) == size
        return header[3], header[4], int.from_bytes(header[5:], 'big') & 0x7fffffff, payload

    def headers(self, block):
        pos = 0
        def number(prefix):
            nonlocal pos
            n = block[pos] & ((1 << prefix) - 1)
            pos += 1
            if n == (1 << prefix) - 1:
                shift = 0
                while True:
                    b = block[pos]
                    pos += 1
                    n += (b & 127) << shift
                    if b < 128:
                        break
                    shift += 7
            return n
        def value():
            nonlocal pos
            compressed = block[pos] & 128
            size = number(7)
            data = block[pos:pos+size]
            pos += size
            return (unhuffman(data) if compressed else data).decode('latin1')
        def indexed(index):
            if index < 62:
                return STATIC_NAMES[index], STATIC_VALUES.get(index, '')
            return self.dynamic[index-62]
        result = {}
        while pos < len(block):
            b = block[pos]
            if b & 128:
                name, val = indexed(number(7))
            elif b & 32 and not b & 64:
                number(5)
                continue
            else:
                incremental = bool(b & 64)
                index = number(6 if incremental else 4)
                name = indexed(index)[0] if index else value()
                val = value()
                if incremental:
                    self.dynamic.insert(0, (name, val))
            result[name] = val
        return result

    def request(self, stream=1, path='/', fields=(), compressed=False, before=b'', body=None, split=False):
        block = b'\x82\x86' + literal(':authority', 'www.example.com', compressed) + literal(':path', path, compressed)
        if body is not None:
            block = b'\x83' + block[1:] + literal('content-length', str(len(body)))
        for name, value in fields:
            block += literal(name, value, compressed)
        flags = 4 | (1 if body is None else 0)
        if split:
            middle = len(block) // 2
            data = frame(1, flags & ~4, stream, block[:middle]) + frame(9, 4, stream, block[middle:])
        else:
            data = frame(1, flags, stream, block)
        if body is not None:
            data += frame(0, 1, stream, body)
        self.send(before + data)
        headers, result = {}, b''
        while True:
            kind, flags, sid, payload = self.read()
            if kind == 4 and not flags & 1:
                self.send(frame(4, 1, 0))
            if sid != stream:
                assert kind != 7, payload
                continue
            assert kind != 3, payload
            if kind == 1:
                headers.update(self.headers(payload))
            elif kind == 0:
                result += payload
                self.send(frame(8, 0, 0, struct.pack('!I', len(payload))))
                self.send(frame(8, 0, stream, struct.pack('!I', len(payload))))
            if kind in (0, 1) and flags & 1:
                return headers, result


def test_h2_huffman_headers_continuation_and_body(tmp_path):
    with origin(lambda m, u, h, b: response(b, headers=[('Priority', 'u=0, i=?1')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
          location / {{ return 200 "$host|$uri|$http_x_custom|$http_cookie";
            add_header X-Huffman www.example.com; add_header X-Short "~"; }}
          location /echo {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            c = H2(n)
            try:
                h, body = c.request(compressed=True, fields=[('x-custom', 'no-cache'), ('cookie', 'a=b'), ('cookie', 'c=d')], split=True)
                assert (h[':status'], h['x-huffman'], h['x-short'], body) == ('200', 'www.example.com', '~', b'www.example.com|/|no-cache|a=b; c=d')
                h, body = c.request(stream=3, path='/echo', body=b'HTTP2 BODY', compressed=True, fields=[('priority', 'u=7, i')])
                assert (h[':status'], h['priority'], body) == ('200', 'u=0, i=?1', b'HTTP2 BODY')
                assert records[0][3] == b'HTTP2 BODY'
            finally:
                c.close()


PRIORITIES = [
    '', '   u=0, i', 'u=1\t,\ti=?1', 'u=7,i=?0', 'u=8,i=?1', 'u=-1', 'u=2,u=bad,i=1',
    'u=0,u=7,i,i=?0', 'u', 'i', 'u=?1,i=4', 'u=2.125',
    'a1_-.**=Token:/!#$%&\'*+-.^_`|~;p=1, u=1',
    'x="hello\\\"world\\\\",u=2', 'x=:YWJjZA==:,i=?1', 'x=::,u=3',
    'x=(1;foo=?0 "a";b token :YWJj:);outer=7, u=6, i', 'x=(),u=5',
    'x=-999999999999999', 'x=123456789012.123', 'x=a19', 'x=:AZaz09+/=:','x="tab\tvalue"',
    'U=1', '1x=1', 'u=', 'u=+', 'u=?', 'u=?2', 'u=1,', 'u=1 x=2',
    'u=1,,i', 'u=1;=', 'u=1;p=', 'x=(1,2)', 'x=(1', 'x=(1;', 'x=(1;)','x=(',
    'x=-', 'x=-.1', 'x=1234567890123.0', 'x=1234567890123456', 'x=1.',
    'x=1.1234', 'x=1.2.3', 'x="unterminated', 'x="bad\\a"', 'x="end\\',
    'x="'+chr(127)+'"', 'x=:a:', 'x=:bad!:', 'x=:unclosed',
    'x='+ 'a'*513, 'x="'+'a'*1025+'"', 'x="'+'\\\"'*1025+'"',
    'x=('+' '.join(['1']*257)+')', 'x=1'+';p'*257,
    ','.join(['a']*1025), 'x=:'+ 'A'*21849 + ':',
]


@pytest.mark.parametrize('priority', PRIORITIES)
def test_h2_priority_dictionary(tmp_path, priority):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; large_client_header_buffers 4 32k; return 200 "$http_priority"; }') as n:
        c = H2(n)
        try:
            h, body = c.request(fields=[('priority', priority)])
            assert h[':status'] == '200'
            assert body == priority.encode()
        finally:
            c.close()


def test_h2_priority_updates_override_combined_headers(tmp_path):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; return 200 "$http_priority"; }') as n:
        c = H2(n)
        try:
            update = frame(16, 0, 0, struct.pack('!I', 1) + b'u=0, i')
            h, body = c.request(fields=[('priority', 'u=7'), ('priority', 'i=?0')], before=update)
            assert (h[':status'], body) == ('200', b'u=7, i=?0')
            update = frame(16, 0, 0, struct.pack('!I', 3) + b'u=1,')
            h, body = c.request(stream=3, fields=[('priority', 'u=2'), ('priority', 'i')], before=update)
            assert (h[':status'], body) == ('200', b'u=2, i')
        finally:
            c.close()


@pytest.mark.parametrize('encoded', [b'\x1e', b'\xff\xff\xff\xff', b'\x1f\xff\xff\xff\xff', b'\x00'])
def test_invalid_hpack_huffman_is_compression_error(tmp_path, encoded):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; return 200 ok; }') as n:
        c = H2(n)
        try:
            block = b'\x82\x86\x84' + b'\x01' + integer(len(encoded), mask=128) + encoded
            c.send(frame(1, 5, 1, block))
            while True:
                kind, flags, stream, data = c.read()
                if kind == 4 and not flags & 1:
                    c.send(frame(4, 1, 0))
                if kind == 7:
                    assert stream == 0 and int.from_bytes(data[4:8], 'big') == 9
                    break
        finally:
            c.close()


def test_huffman_field_split_across_continuation(tmp_path):
    value = 'abcdefghijklmnopqrstuvwxyz0123456789' * 200
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; large_client_header_buffers 4 16k; return 200 "$http_x_long"; }') as n:
        c = H2(n)
        try:
            h, body = c.request(fields=[('x-long', value)], compressed=True, split=True)
            assert (h[':status'], body) == ('200', value.encode())
        finally:
            c.close()
