"""ASN.1 command line generation, decoding, and diagnostic contracts."""
import base64

import pytest


@pytest.mark.parametrize("expression,hex_der", [
    ("NULL", "0500"), ("BOOL:TRUE", "0101ff"), ("BOOLEAN:FALSE", "010100"),
    ("INTEGER:0", "020100"), ("INT:127", "02017f"),
    ("INT:128", "02020080"), ("INT:256", "02020100"),
    ("INT:-1", "0201ff"), ("INT:-128", "020180"),
    ("INT:-129", "0202ff7f"), ("INT:-256", "0202ff00"),
    ("INTEGER:0x123456789ABCDEF0123456789", "020d0123456789abcdef0123456789"),
    ("ENUMERATED:5", "0a0105"), ("ENUM:-2", "0a01fe"),
    ("OID:1.2.840.113549.1.1.1", "06092a864886f70d010101"),
    ("OBJECT:2.999.3", "0603883703"),
    ("OCTETSTRING:hello", "040568656c6c6f"), ("OCTETSTRING", "0400"),
    ("FORMAT:HEX,OCTETSTRING:00:FF:80", "040300ff80"),
    ("BITSTRING:A", "03020041"), ("BITSTRING", "030100"),
    ("FORMAT:HEX,BITSTR:80", "03020080"),
    ("FORMAT:BITLIST,BITSTRING:0,7,8,15", "0303008181"),
    ("FORMAT:BITLIST,BITSTRING:1,9", "0303064040"),
    ("UTF8:abc", "0c03616263"), ("FORMAT:UTF8,UTF8:é€😀", "0c09c3a9e282acf09f9880"),
    ("FORMAT:UTF8,BMP:é€", "1e0400e920ac"),
    ("FORMAT:UTF8,UNIV:😀", "1c040001f600"),
    ("BMP:AB", "1e0400410042"), ("UNIV:A", "1c0400000041"),
    ("IA5:abc@xyz", "16076162634078797a"),
    ("PRINTABLE:A +?", "130441202b3f"),
    ("T61:abc", "1403616263"), ("VISIBLE:ABC", "1a03414243"),
    ("GENSTR:ABC", "1b03414243"), ("NUMERIC:12 3", "120431322033"),
    ("UTCTIME:491231235959Z", "170d3439313233313233353935395a"),
    ("UTC:500101000000+0100", "17113530303130313030303030302b30313030"),
    ("GENTIME:20500101000000Z", "180f32303530303130313030303030305a"),
    ("GENERALIZEDTIME:20240229123456.123Z", "181332303234303232393132333435362e3132335a"),
    ("EXP:0,INTEGER:1", "a003020101"),
    ("EXPLICIT:31A,INTEGER:1", "7f1f03020101"),
    ("EXP:3P,INTEGER:1", "e303020101"),
    ("EXP:16U,INTEGER:1", "3003020101"),
    ("IMP:2,INTEGER:1", "820101"),
    ("IMPLICIT:128C,UTF8:a", "9f81000161"),
    ("SEQWRAP,SETWRAP,INTEGER:1", "30053103020101"),
    ("BITWRAP,INTEGER:1", "030400020101"),
    ("OCTWRAP,INTEGER:1", "0403020101"),
    ("IMP:5,SEQWRAP,INTEGER:1", "a503020101"),
])
def test_generator_exact_der(run_cli, tmp_path, expression, hex_der):
    output = tmp_path / "value.der"
    result = run_cli("asn1parse", "-genstr", expression, "-out", str(output), "-noout")
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == bytes.fromhex(hex_der)
    parsed = run_cli("asn1parse", "-inform", "DER", "-in", str(output))
    assert parsed.exit_code == 0, parsed.stderr
    assert "Error in encoding" not in parsed.stdout


@pytest.mark.parametrize("expression,message", [
    ("NO_SUCH_TAG:1", "unknown tag"), ("NULL:value", "illegal null value"),
    ("BOOL:maybe", "illegal boolean"), ("FORMAT:HEX,BOOL:ff", "not ascii format"),
    ("INT:abc", "illegal integer"), ("INT:0x", "illegal integer"),
    ("FORMAT:HEX,INT:01", "integer not ascii format"),
    ("OID:1.99.1", "illegal object"), ("FORMAT:HEX,OID:2A", "object not ascii format"),
    ("UTC:240230000000Z", "illegal time value"),
    ("UTC:240101250000Z", "illegal time value"),
    ("GENTIME:20230229000000Z", "illegal time value"),
    ("FORMAT:HEX,UTC:00", "time not ascii format"),
    ("FORMAT:HEX,UTF8:41", "illegal format"),
    ("FORMAT:UTF8,BITSTRING:a", "illegal bitstring format"),
    ("FORMAT:BITLIST,OCTETSTRING:1", "illegal bitstring format"),
    ("FORMAT:HEX,OCTETSTRING:0", "illegal hex"),
    ("FORMAT:BITLIST,BITSTRING:1,x", "list error"),
    ("FORMAT:UNKNOWN,INT:1", "unknown format"), ("FORMAT,INT:1", "unknown format"),
    ("IMP:1,IMP:2,INT:1", "illegal nested tagging"),
    ("IMP:1,EXP:2,INT:1", "illegal implicit tag"),
    ("EXP:1Q,INT:1", "invalid modifier"),
    ("EXP:1," * 21 + "INT:1", "depth exceeded"),
    ("SEQUENCE:missing", "sequence or set needs config"),
    ("PRINTABLE:@", "illegal characters"),
    ("NUMERIC:abc", "illegal characters"),
    ("FORMAT:UTF8,IA5:é", "illegal characters"),
    ("FORMAT:UTF8,BMP:😀", "illegal characters"),
])
def test_generator_rejects_bad_values(run_cli, expression, message):
    result = run_cli("asn1parse", "-genstr", expression)
    assert result.exit_code == 1
    assert message in result.stderr.lower()


def test_generator_config_and_set_order(run_cli, tmp_path):
    config = tmp_path / "asn.cnf"
    config.write_text("asn1=SEQUENCE:outer\n[outer]\na=SET:members\nb=SEQUENCE\n"
                      "[members]\na=INTEGER:2\nb=INTEGER:1\n")
    out = tmp_path / "out.der"
    result = run_cli("asn1parse", "-genconf", str(config), "-out", str(out), "-i")
    assert result.exit_code == 0, result.stderr
    assert out.read_bytes() == bytes.fromhex("300a31060201010201023000")
    assert "INTEGER           :01" in result.stdout


@pytest.mark.parametrize("hex_der,fragment,code", [
    ("02020001", "BAD INTEGER:[0001]", 0),
    ("0200", "BAD INTEGER:[]", 0),
    ("0a020001", "BAD ENUMERATED:[0001]", 0),
    ("060180", "BAD OBJECT:[80]", 0),
    ("0600", "BAD OBJECT:[]", 0),
    ("010200ff", "BAD BOOLEAN:0:[00FF]", 0),
    ("0100", "BAD BOOLEAN:[]", 0),
    ("040300ff80", "[HEX DUMP]:00FF80", 0),
    ("0403616263", ":abc", 0),
    ("30800201010000", "EOC", 0),
    ("9f81000161", "cont [ 128 ]", 0),
    ("420141", "appl [ 2 ]", 0),
    ("c20141", "priv [ 2 ]", 0),
    ("1f1f0141", "<ASN1 31>", 0),
    ("020201", "Error in encoding", 1),
    ("0480", "Error in encoding", 1),
    ("0489ffffffffffffffffff", "Error in encoding", 1),
    ("1f80808080808080808000", "Error in encoding", 1),
    ("30" * 140, "Error in encoding", 1),
])
def test_parser_diagnostics(run_cli, tmp_path, hex_der, fragment, code):
    path = tmp_path / "input.der"
    path.write_bytes(bytes.fromhex(hex_der))
    result = run_cli("asn1parse", "-in", str(path), "-inform", "DER")
    assert result.exit_code == code, result.stderr
    assert fragment in result.stdout


def test_strparse_wrappers_and_pem(run_cli, tmp_path):
    path = tmp_path / "nested.der"
    path.write_bytes(bytes.fromhex("3005040302012a"))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path),
                     "-strparse", "2")
    assert result.exit_code == 0, result.stderr
    assert "INTEGER           :2A" in result.stdout
    pem = tmp_path / "value.pem"
    pem.write_text("-----BEGIN ASN1-----\n" + base64.b64encode(bytes.fromhex("02012a")).decode()
                   + "\n-----END ASN1-----\n")
    result = run_cli("asn1parse", "-inform", "PEM", "-in", str(pem))
    assert result.exit_code == 0
    assert "INTEGER           :2A" in result.stdout


@pytest.mark.parametrize("item,hex_der,expected", [
    ("INT32", "02017f", "127"), ("INT32", "020180", "-128"),
    ("UINT32", "020500ffffffff", "4294967295"),
    ("INT64", "02087fffffffffffffff", "9223372036854775807"),
    ("INT64", "02088000000000000000", "-9223372036854775808"),
    ("UINT64", "020900ffffffffffffffff", "18446744073709551615"),
    ("LONG", "0201ff", "-1"), ("ZLONG", "020101", "1"),
    ("BIGNUM", "0203010001", "10001"),
    ("ASN1_BOOLEAN", "0101ff", "TRUE"),
    ("ASN1_NULL", "0500", "NULL"),
    ("ASN1_UTCTIME", "170d3439313233313233353935395a", "Dec 31 23:59:59 2049 GMT"),
    ("ASN1_GENERALIZEDTIME", "180f32303530303130313030303030305a", "Jan  1 00:00:00 2050 GMT"),
    ("ASN1_UTF8STRING", "0c03e282ac", r"\U20AC"),
    ("ASN1_BMPSTRING", "1e020041", "A"),
    ("ASN1_UNIVERSALSTRING", "1c040001f600", r"\W0001F600"),
    ("BASIC_CONSTRAINTS", "30060101ff020101", "ca: TRUE"),
    ("RSA_PSS_PARAMS", "3000", "hashAlgorithm: <ABSENT>"),
    ("X509_ALGOR", "300d06092a864886f70d0101010500", "rsaEncryption"),
])
def test_item_primitive_printing(run_cli, tmp_path, item, hex_der, expected):
    path = tmp_path / "item.der"
    path.write_bytes(bytes.fromhex(hex_der))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 0, result.stderr
    assert expected in result.stdout


@pytest.mark.parametrize("item,hex_der,message", [
    ("INT32", "02050080000000", "too large"),
    ("UINT32", "0201ff", "illegal negative value"),
    ("UINT64", "0209010000000000000000", "too large"),
    ("INT64", "0209008000000000000000", "too large"),
    ("ASN1_BIT_STRING", "030208ff", "invalid bit string bits left"),
    ("ASN1_INTEGER", "02020001", "illegal padding"),
    ("ASN1_BMPSTRING", "1e0141", "bmpstring is wrong length"),
    ("ASN1_UNIVERSALSTRING", "1c03414243", "universalstring is wrong length"),
    ("BASIC_CONSTRAINTS", "3003040101", "wrong tag"),
])
def test_item_decoding_errors(run_cli, tmp_path, item, hex_der, message):
    path = tmp_path / "bad.der"
    path.write_bytes(bytes.fromhex(hex_der))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 1
    assert message in result.stderr.lower()
