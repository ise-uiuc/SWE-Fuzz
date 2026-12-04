import pytest

from test_r1_x509 import cert, key_file, ok
from test_r1_der_extensions import tlv, seq, aset, integer, utf, OID, CN


@pytest.mark.parametrize("flag,hidden", [
    ("no_header", "Certificate:\n"), ("no_version", "Version:"),
    ("no_serial", "Serial Number:"), ("no_signame", "        Signature Algorithm:"),
    ("no_validity", "Not Before:"), ("no_subject", "Subject:"),
    ("no_issuer", "Issuer:"), ("no_pubkey", "Subject Public Key Info:"),
    ("no_sigdump", "Signature Value:"), ("no_extensions", "X509v3 Basic Constraints:"),
])
def test_certificate_print_flags(run_cli, tmp_path, flag, hidden):
    path, _ = cert(run_cli, tmp_path, "sample", "basicConstraints=CA:FALSE")
    default = ok(run_cli, "x509", "-in", path, "-noout", "-text").stdout
    assert hidden in default
    filtered = ok(run_cli, "x509", "-in", path, "-noout", "-text", "-certopt", flag).stdout
    assert hidden not in filtered


@pytest.mark.parametrize("flags,expected", [
    ("RFC2253", r"CN=\C3\A9\E2\82\AC\F0\9F\98\80"),
    ("RFC2253,-utf8", r"CN=\E9\U20AC\W0001F600"),
    ("RFC2253,-esc_msb", "CN=é€😀"),
    ("RFC2253,show_type", r"CN=UTF8STRING:\C3\A9"),
    ("RFC2253,dump_all", "CN=#0C09C3A9E282ACF09F9880"),
    ("RFC2253,oid", r"2.5.4.3=\C3\A9"),
    ("multiline,-esc_msb,utf8", "é€😀"),
])
def test_name_string_print_modes(run_cli, tmp_path, flags, expected):
    key = key_file(tmp_path)
    conf = tmp_path / "req.cnf"
    conf.write_text("[req]\ndistinguished_name=dn\nstring_mask=utf8only\n[dn]\n")
    path = tmp_path / "request.pem"
    ok(run_cli, "req", "-new", "-key", key, "-config", conf, "-utf8", "-subj", "/CN=é€😀", "-out", path)
    result = ok(run_cli, "req", "-in", path, "-subject", "-noout", "-nameopt", flags)
    assert expected in result.stdout


@pytest.mark.parametrize("value,expected", [
    (aset(utf("First"), tlv(19, b"Second"), tlv(22, b"Third")), "Third"),
    (aset(integer(42), tlv(1, b"\xff")), "unable to print attribute"),
    (aset(tlv(18, b"123"), tlv(20, b"Teletex")), "Teletex"),
])
def test_request_attribute_printing(run_cli, tmp_path, value, expected):
    key = key_file(tmp_path)
    public = tmp_path / "public.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER", "-out", public)
    name = seq(aset(seq(CN, utf("Request"))))
    info = seq(integer(0), name, public.read_bytes(), tlv(0xa0, seq(OID, value)))
    path = tmp_path / "request.der"
    path.write_bytes(seq(info, bytes.fromhex("300506032b6570"), tlv(3, b"\x00" + bytes(64))))
    result = ok(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout")
    assert expected in result.stdout
    assert "1.2.3.4" in result.stdout
    filtered = ok(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout",
                   "-reqopt", "no_attributes,no_pubkey,no_sigdump").stdout
    assert "Attributes:" not in filtered
    assert "Public Key Algorithm:" not in filtered
    assert "Signature Value:" not in filtered


@pytest.mark.parametrize("item,data,message", [
    ("X509", b"\x30\x80\x00\x00", "field missing"),
    ("ASN1_INTEGER", b"\x02\x80", "header too long"),
    ("ASN1_BIT_STRING", b"\x03\x00", "string too short"),
    ("ASN1_BOOLEAN", b"\x01\x02\x00\x00", "boolean is wrong length"),
    ("ASN1_NULL", b"\x05\x01\x00", "null is wrong length"),
    ("GENERAL_NAME", tlv(0x89, b"a"), "no matching choice type"),
    ("X509_VAL", seq(tlv(12, b"wrong"), tlv(23, b"300101000000Z")), "mstring wrong tag"),
    ("INT32", bytes.fromhex("0205ff7fffffff"), "too small"),
    ("LONG", bytes.fromhex("0209010000000000000000"), "integer too large for long"),
])
def test_template_decoder_errors(run_cli, tmp_path, item, data, message):
    path = tmp_path / "bad.der"
    path.write_bytes(data)
    result = run_cli("asn1parse", "-in", str(path), "-inform", "DER", "-item", item)
    assert result.exit_code == 1
    assert message in result.stderr.lower()


def test_generator_recursion_limit(run_cli, tmp_path):
    conf = tmp_path / "recursive.cnf"
    conf.write_text("asn1=SEQ:recursive\n[recursive]\nvalue=SEQ:recursive\n")
    result = run_cli("asn1parse", "-genconf", str(conf))
    assert result.exit_code == 1
    assert "illegal nested tagging" in result.stderr


def test_asn1_parser_recursion_limit(run_cli, tmp_path):
    value = integer(1)
    for _ in range(130):
        value = seq(value)
    path = tmp_path / "deep.der"
    path.write_bytes(value)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path))
    assert result.exit_code == 1
    assert "BAD RECURSION DEPTH" in result.stdout
