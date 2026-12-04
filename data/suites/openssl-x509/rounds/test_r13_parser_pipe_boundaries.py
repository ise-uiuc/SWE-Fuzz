"""File-size limits expose checked writes in the ASN.1 CLI formatter."""
import pytest

from test_r1_der_extensions import tlv, OID, CN
from test_r1_x509 import ok
from test_r13_output_limit import limited_output


# The formatter pads the universal type name to eighteen characters.
@pytest.mark.parametrize("data,name,value", [
    (tlv(1, b"\xff"), "BOOLEAN", ":255"),
    (tlv(1), "BOOLEAN", ":BAD BOOLEAN:[]"),
    (tlv(1, b"\x00\xff"), "BOOLEAN", ":BAD BOOLEAN:0:[00FF]"),
    (CN, "OBJECT", ":commonName"),
    (OID, "OBJECT", ":1.2.3.4"),
    (tlv(6, b"\x80"), "OBJECT", ":BAD OBJECT:[80]"),
    (tlv(2, b"\x01"), "INTEGER", ":01"),
    (tlv(2, b"\xff"), "INTEGER", ":-01"),
    (tlv(2, b"\0"), "INTEGER", ":00"),
    (tlv(2, b"\0\0"), "INTEGER", ":BAD INTEGER:[0000]"),
    (tlv(2), "INTEGER", ":BAD INTEGER:[]"),
    (tlv(10, b"\x01"), "ENUMERATED", ":01"),
    (tlv(10, b"\xff"), "ENUMERATED", ":-01"),
    (tlv(10, b"\0"), "ENUMERATED", ":00"),
    (tlv(10, b"\0\0"), "ENUMERATED", ":BAD ENUMERATED:[0000]"),
    (tlv(10), "ENUMERATED", ":BAD ENUMERATED:[]"),
    (tlv(4, b"abc"), "OCTET STRING", ":abc"),
    (tlv(4, b"\x00\xff"), "OCTET STRING", "[HEX DUMP]:00FF"),
    (tlv(12, b"abc"), "UTF8STRING", ":abc"),
    (tlv(12), "UTF8STRING", ":"),
    (tlv(5), "NULL", ""),
    (tlv(0x81, b"x"), "cont [ 1 ]", ""),
], ids=["true", "empty-bool", "bad-bool", "known-oid", "unknown-oid", "bad-oid",
        "int", "negative-int", "zero-int", "padded-int", "empty-int", "enum",
        "negative-enum", "zero-enum", "padded-enum", "empty-enum", "octets",
        "hex-octets", "utf8", "empty-utf8", "null", "context"])
def test_parser_checked_writes_to_full_output(run_cli, tmp_path, data, name, value):
    path = tmp_path / "parse.der"
    path.write_bytes(data)
    control = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path)
    expected = f"{0:5d}:d={0:<2d} hl=2 l={data[1]:4d} prim: {name:18}{value}\n"
    assert control.stdout == expected
    header = f"{0:5d}:d={0:<2d} hl=2 l={data[1]:4d} prim: "
    chunks = [(header, True), (f"{name:18}", True)]
    if ":BAD " in value:
        bad, rest = value.split(":[", 1)
        if name == "BOOLEAN" and data[1]:
            chunks += [(":BAD BOOLEAN", True), (":0", False)]
        else:
            chunks += [(bad, True)]
        chunks += [(":[", True)]
        chunks += [(rest[:-1][i:i + 2], True) for i in range(0, len(rest) - 1, 2)]
        chunks += [("]", True)]
    elif name == "BOOLEAN":
        chunks += [(value, False)]
    elif name == "OBJECT":
        chunks += [(":", True), (value[1:], False)]
    elif name in ("INTEGER", "ENUMERATED"):
        chunks += [(":", True)]
        digits = value[1:]
        if digits.startswith("-"):
            chunks += [("-", True)]
            digits = digits[1:]
        chunks += [(digits[i:i + 2], True) for i in range(0, len(digits), 2)]
    elif name == "OCTET STRING" and value.startswith("[HEX"):
        chunks += [("[HEX DUMP]:", True), ("00", True), ("FF", True)]
    elif value:
        chunks += [(":", True)]
        if value[1:]:
            chunks += [(value[1:], True)]
    chunks += [("\n", True)]
    output = tmp_path / "limited.txt"
    for limit in range(len(expected)):
        rendered = b""
        code = 0
        for chunk, checked in chunks:
            encoded = chunk.encode()
            if len(rendered) + len(encoded) <= limit:
                rendered += encoded
            elif checked:
                code = 1
                break
        failed = limited_output(run_cli, output, limit, "asn1parse", "-inform", "DER", "-in", path)
        assert output.read_bytes() == rendered + bytes(limit - len(rendered))
        assert failed.returncode == code
        if failed.stderr:
            error = (b"invalid object encoding" if name == "OBJECT" else
                     b"illegal zero content" if not data[1] else b"illegal padding")
            assert ":BAD " in value
            assert error in failed.stderr
