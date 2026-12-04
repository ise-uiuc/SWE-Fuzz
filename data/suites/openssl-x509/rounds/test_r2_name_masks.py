"""Name string types and OID-specific size limits through req."""
import pytest

from test_r1_x509 import key_file, ok
from test_r1_der_extensions import seq, aset, tlv, CN
from test_r2_verify import children


@pytest.mark.parametrize("mask,value,tag,encoded", [
    ("default", "ASCII", 19, b"ASCII"),
    ("default", "é", 20, b"\xe9"),
    ("nombstr", "é", 20, b"\xe9"),
    ("pkix", "é", 30, b"\x00\xe9"),
    ("pkix", "€", 30, b"\x20\xac"),
    ("pkix", "😀", 12, "😀".encode()),
    ("utf8only", "ASCII", 12, b"ASCII"),
    ("MASK:0x800", "AB", 30, b"\x00A\x00B"),
    ("MASK:0x4", "é", 20, b"\xe9"),
    ("MASK:0x2", "Printable +?", 19, b"Printable +?"),
])
def test_name_mask_exact_encoding(run_cli, tmp_path, mask, value, tag, encoded):
    config = tmp_path / "request.cnf"
    config.write_text("[req]\ndistinguished_name=dn\nstring_mask=" + mask + "\n[dn]\n")
    output = tmp_path / "request.der"
    ok(run_cli, "req", "-new", "-key", key_file(tmp_path), "-config", config, "-utf8", "-subj", "/CN=" + value.replace("+", r"\+"),
       "-outform", "DER", "-out", output)
    name = children(children(output.read_bytes())[0])[1]
    assert name == seq(aset(seq(CN, tlv(tag, encoded))))
    result = ok(run_cli, "req", "-inform", "DER", "-in", output, "-noout", "-subject", "-nameopt", "RFC2253,dump_all")
    assert result.stdout == "subject=CN=#" + tlv(tag, encoded).hex().upper() + "\n"


@pytest.mark.parametrize("subject,message", [
    ("/C=U", "string too short"),
    ("/C=USA", "string too long"),
    ("/CN=" + "x"*65, "string too long"),
    ("/O=" + "x"*65, "string too long"),
    ("/OU=" + "x"*65, "string too long"),
    ("/emailAddress=" + "x"*129, "string too long"),
    ("/emailAddress=ü@example.test", "illegal characters"),
    ("/DC=é", "illegal characters"),
])
def test_name_attribute_limits(run_cli, tmp_path, subject, message):
    config = tmp_path / "request.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)), "-config", str(config), "-utf8", "-subj", subject)
    assert result.exit_code == 1
    assert message in result.stderr.lower()


@pytest.mark.parametrize("mask", ["MASK:", "MASK:0x2x", "unknown", "UTF8ONLY"])
def test_invalid_name_mask(run_cli, tmp_path, mask):
    config = tmp_path / "request.cnf"
    config.write_text("[req]\ndistinguished_name=dn\nstring_mask=" + mask + "\n[dn]\n")
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)), "-config", str(config), "-subj", "/CN=name")
    assert result.exit_code == 1
    assert "Invalid global string mask setting " + mask in result.stderr
