"""ASN.1 BIO framing through the PKCS#7 file conversion command."""
import pytest

from test_r1_der_extensions import seq, tlv, exp

DATA_OID = bytes.fromhex("06092a864886f70d010701")


@pytest.mark.parametrize("size", [0, 1, 16383, 16384, 16385, 65536])
@pytest.mark.parametrize("ber", [False, True])
def test_pkcs7_data_file_framing(run_cli, tmp_path, size, ber):
    payload = (bytes(range(256)) * ((size + 255) // 256))[:size]
    expected = seq(DATA_OID, exp(0, tlv(4, payload)))
    if ber:
        # Nested indefinite SEQUENCE, explicit wrapper, and constructed OCTET STRING.
        chunks = b"".join(tlv(4, payload[i:i+4096]) for i in range(0, size, 4096))
        encoded = b"\x30\x80" + DATA_OID + b"\xa0\x80\x24\x80" + chunks + b"\x00\x00" * 3
    else:
        encoded = expected
    source, destination = tmp_path / "data.p7b", tmp_path / "canonical.der"
    source.write_bytes(encoded)
    result = run_cli("pkcs7", "-inform", "DER", "-in", str(source), "-outform", "DER", "-out", str(destination))
    assert result.exit_code == 0, result.stderr
    assert destination.read_bytes() == expected


@pytest.mark.parametrize("encoded,message", [
    (bytes.fromhex("3f81"), "not enough data"),
    (bytes.fromhex("3f1f"), "not enough data"),
    (bytes.fromhex("3f1f00"), "wrong tag"),
    (bytes.fromhex("3f81818181818100"), "header too long"),
    (bytes.fromhex("3089010000000000000000"), "too long"),
    (bytes.fromhex("3084ffffffff00"), "too long"),
    (bytes.fromhex("30847fffffff00"), "not enough data"),
    (bytes.fromhex("308201"), "not enough data"),
    (bytes.fromhex("3080"), "not enough data"),
    (b"\x30\x80" + DATA_OID + b"\xa0\x80\x04\x01x\x00\x00", "not enough data"),
])
def test_pkcs7_incomplete_and_oversized_headers(run_cli, tmp_path, encoded, message):
    source = tmp_path / "invalid.p7b"
    source.write_bytes(encoded)
    result = run_cli("pkcs7", "-inform", "DER", "-in", str(source), "-outform", "DER")
    assert result.exit_code == 1
    assert "unable to load PKCS7 object" in result.stderr
    assert message in result.stderr
