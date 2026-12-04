"""User-visible boolean aliases, large integers, name bounds and mask syntax."""
import pytest

from test_r1_der_extensions import seq, aset, tlv, CN
from test_r1_x509 import cert, key_file, ok
from test_r2_asn1_templates import integer
from test_r3_printing import csr
from test_r2_extension_config import request
from test_r8_string_tables import configuration
from test_r2_verify import children


@pytest.mark.parametrize("value,truth", [(v, True) for v in ["true", "Y", "y", "YES", "yes"]]
                         + [(v, False) for v in ["false", "N", "n", "NO", "no"]])
def test_extension_boolean_aliases(run_cli, tmp_path, value, truth):
    result, path = request(run_cli, tmp_path, "basicAttConstraints=authority:" + value + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert "authority:" + ("TRUE" if truth else "FALSE") in text


@pytest.mark.parametrize("mask,message", [
    ("PRINTABLESTRING|", "invalid string table value"),
    ("|PRINTABLESTRING", "invalid string table value"),
    ("EXP", "invalid string table value"),
    ("NULL", "invalid string table value"),
    ("INT", "invalid string table value"),
])
def test_string_table_invalid_mask_members(run_cli, tmp_path, mask, message):
    config = configuration(tmp_path, "mask:" + mask + ",flags:nomask")
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subj", "/CN=Alice")
    assert result.exit_code == 1
    assert message in result.stderr


def test_directory_string_mask_alias(run_cli, tmp_path):
    config = configuration(tmp_path, "mask:DIR,flags:nomask")
    output = tmp_path / "request.der"
    ok(run_cli, "req", "-new", "-utf8", "-key", key_file(tmp_path), "-config", config,
       "-subj", "/customName=Alice", "-outform", "DER", "-out", output)
    assert children(children(output.read_bytes())[0])[1] == seq(
        aset(seq(bytes.fromhex("06042a038767"), tlv(19, b"Alice"))))


@pytest.mark.parametrize("negative", [False, True])
def test_extension_large_integer_hex_rendering(run_cli, tmp_path, negative):
    value = (-1 if negative else 1) * 2**160
    result, path = request(run_cli, tmp_path, "basicConstraints=CA:TRUE,pathlen:" + str(value) + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert "pathlen:" + ("-" if negative else "") + "0x01" + "00" * 20 in text


@pytest.mark.parametrize("negative", [False, True])
def test_long_certificate_serial_text(run_cli, tmp_path, negative):
    value = (-1 if negative else 1) * (2**160 + 1)
    path, _ = cert(run_cli, tmp_path, "large", serial=value)
    text = ok(run_cli, "x509", "-in", path, "-text", "-noout").stdout
    expected = "\n            " + (" (Negative)" if negative else "") + "01:" + "00:" * 19 + "01\n"
    assert "Serial Number:" + expected in text
    assert ok(run_cli, "x509", "-in", path, "-serial", "-noout").stdout == (
        "serial=" + ("-" if negative else "") + "01" + "00" * 19 + "01\n")


def test_legacy_name_escaped_output_size_limit(run_cli, tmp_path):
    # DER fits X509_NAME_MAX, but four output characters per NUL exceed
    # X509_NAME_oneline's separate NAME_ONELINE_MAX limit.
    path = csr(run_cli, tmp_path, name=seq(aset(seq(CN, tlv(12, bytes(262144))))))
    result = run_cli("req", "-inform", "DER", "-in", str(path), "-subject", "-noout", "-nameopt", "compat")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "subject=(null)\n"


def test_der_name_input_size_limit(run_cli, tmp_path):
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(CN, tlv(12, b"A" * 1048576)))))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "X509_NAME")
    assert result.exit_code == 1
    assert "Error parsing item X509_NAME" in result.stderr
    assert "too long" in result.stderr
