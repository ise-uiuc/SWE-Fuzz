"""String-table modules select exact subject encodings through openssl req."""
import pytest

from test_r1_x509 import key_file, ok
from test_r1_der_extensions import tlv, seq, aset
from test_r2_verify import children


def configuration(directory, table, *, name="customName", oid="Long Custom Name,1.2.3.999", extra=""):
    path = directory / "strings.cnf"
    path.write_text(
        "openssl_conf=init\n[init]\noid_section=oids\nstbl_section=strings\n"
        + extra + "[oids]\ncustomName=" + oid + "\n[strings]\n"
        + name + "=" + table + "\n[req]\ndistinguished_name=dn\n[dn]\n"
    )
    return path


@pytest.mark.parametrize("mask,text,tag,raw", [
    ("NUMERICSTRING", "12 34", 18, b"12 34"),
    ("PRINTABLESTRING", "A +?", 19, b"A +?"),
    ("IA5STRING", "a@b", 22, b"a@b"),
    ("T61STRING", "éÿ", 20, b"\xe9\xff"),
    ("BMPSTRING", "Aé€", 30, "Aé€".encode("utf-16-be")),
    ("UNIVERSALSTRING", "A€😀", 28, "A€😀".encode("utf-32-be")),
    ("UTF8STRING", "Aé€😀", 12, "Aé€😀".encode()),
    ("NUMERICSTRING|PRINTABLESTRING", "123", 18, b"123"),
    ("NUMERICSTRING|PRINTABLESTRING", "Abc", 19, b"Abc"),
    ("PRINTABLESTRING|T61STRING", "é", 20, b"\xe9"),
    ("T61STRING|BMPSTRING", "€", 30, b"\x20\xac"),
    ("BMPSTRING|UNIVERSALSTRING", "😀", 28, bytes.fromhex("0001f600")),
])
def test_custom_subject_string_type(run_cli, tmp_path, mask, text, tag, raw):
    config = configuration(tmp_path, "min:1,max:8,mask:" + mask + ",flags:nomask")
    output = tmp_path / "request.der"
    ok(run_cli, "req", "-new", "-utf8", "-key", key_file(tmp_path), "-config", config,
       "-subj", "/customName=" + text.replace("+", "\\+"), "-outform", "DER", "-out", output)
    subject = children(children(output.read_bytes())[0])[1]
    assert subject == seq(aset(seq(bytes.fromhex("06042a038767"), tlv(tag, raw))))


@pytest.mark.parametrize("mask,text", [
    ("NUMERICSTRING", "A"), ("PRINTABLESTRING", "@"),
    ("IA5STRING", "é"), ("T61STRING", "€"), ("BMPSTRING", "😀"),
])
def test_custom_string_type_rejects_unrepresentable_character(run_cli, tmp_path, mask, text):
    config = configuration(tmp_path, "mask:" + mask + ",flags:nomask")
    result = run_cli("req", "-new", "-utf8", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subj", "/customName=" + text)
    assert result.exit_code == 1
    assert "ASN1_mbstring_ncopy:illegal characters" in result.stderr


@pytest.mark.parametrize("name,table,message", [
    ("commonName", "min:5,max:2", "passed invalid argument"),
    ("UnknownStringTableName", "min:1", "name=UnknownStringTableName"),
    ("commonName", "mask:0", "field=mask, value=0"),
    ("commonName", "mask:0x0", "field=mask, value=0x0"),
    ("commonName", "min:1,", "invalid string table value"),
])
def test_string_table_module_rejection(run_cli, tmp_path, name, table, message):
    config = configuration(tmp_path, table, name=name)
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subj", "/CN=Alice")
    assert result.exit_code == 1
    assert message in result.stderr


def test_string_table_redefinition_clears_nomask(run_cli, tmp_path):
    config = configuration(tmp_path, "min:1,max:8,mask:PRINTABLESTRING|UTF8STRING,flags:nomask",
                           extra="stbl_section.second=updated\n")
    config.write_text(config.read_text() +
                      "[updated]\ncustomName=flags:none\n")
    output = tmp_path / "request.der"
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subj", "/customName=Alice",
                     "-outform", "DER", "-out", str(output))
    # req defaults to utf8only; flags:none restores the global-mask intersection.
    assert result.exit_code == 0, result.stderr
    subject = children(children(output.read_bytes())[0])[1]
    assert subject == seq(aset(seq(bytes.fromhex("06042a038767"), tlv(12, b"Alice"))))


@pytest.mark.parametrize("module", ["oid_section", "stbl_section"])
def test_missing_asn1_module_section(run_cli, tmp_path, module):
    config = tmp_path / "missing.cnf"
    config.write_text("openssl_conf=init\n[init]\n" + module + "=missing\n"
                      "[req]\ndistinguished_name=dn\n[dn]\n")
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subj", "/CN=Alice")
    assert result.exit_code == 1
    assert "error loading section" in result.stderr
    assert "module=" + module + ", value=missing" in result.stderr


@pytest.mark.parametrize("oid", ["Long Name,", "1.99.1", "Long Name,1.99.1"])
def test_invalid_oid_module_entry(run_cli, tmp_path, oid):
    config = configuration(tmp_path, "min:1", oid=oid)
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subj", "/CN=Alice")
    assert result.exit_code == 1
    assert "oid_module_init:adding object" in result.stderr
