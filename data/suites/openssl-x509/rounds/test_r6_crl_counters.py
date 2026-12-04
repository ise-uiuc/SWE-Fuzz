"""ASCII ASN.1 integer readers/writers through CA CRL number files."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT


def crl_config(run_cli, directory, raw):
    root = cert(run_cli, directory, "root", CA_EXT)
    index, counter = directory / "index", directory / "number"
    index.write_text("")
    counter.write_bytes(raw)
    config = directory / "ca.cnf"
    config.write_text("[ca]\ndefault_ca=issuer\n[issuer]\n"
                      f"database={index}\ncertificate={root[0]}\nprivate_key={root[1]}\n"
                      f"crlnumber={counter}\ndefault_md=default\ndefault_crl_days=30\n")
    return config, counter


def ascii_integer(value):
    text = f"{value:X}"
    if len(text) % 2:
        text = "0" + text
    return "\\\n".join(text[i:i+70] for i in range(0, len(text), 70))


@pytest.mark.parametrize("raw,value", [
    (b"01\r\n", 1), (b"01\r", 1), (b"01", 1),
    (b"00\n", 0), (b"000001\n", 1), (b"abCd\n", 0xabcd),
    (b"01 ignored\n", 1), (b"123\\\n34\n", 0x1234),
    (b"123\\\n345\\\n56\n", 0x123456),
    (b"001\\\n02\n", 2),
    ((b"FF" * 40) + b"\n", 2**320 - 1),
])
def test_crl_counter_ascii_read_and_increment(run_cli, tmp_path, raw, value):
    config, counter = crl_config(run_cli, tmp_path, raw)
    output = tmp_path / "crl.pem"
    ok(run_cli, "ca", "-config", config, "-gencrl", "-crl_lastupdate", "20250101000000Z",
       "-crl_nextupdate", "20400101000000Z", "-out", output)
    result = ok(run_cli, "crl", "-in", output, "-noout", "-crlnumber")
    assert result.stdout == "crlNumber=0x" + ascii_integer(value) + "\n"
    assert counter.read_text() == ascii_integer(value + 1) + "\n"


@pytest.mark.parametrize("raw,message", [
    (b"", "short line"), (b"\n", "short line"), (b"\r\n", "short line"),
    (b"A\n", "short line"), (b"GG\n", "short line"), (b"1G\n", "short line"),
    (b"123\n", "odd number of chars"), (b"AB\\\nCD\n", "odd number of chars"),
    (b"123\\\n", "short line"),
])
def test_crl_counter_bad_ascii_is_rejected(run_cli, tmp_path, raw, message):
    config, counter = crl_config(run_cli, tmp_path, raw)
    result = run_cli("ca", "-config", str(config), "-gencrl", "-crl_lastupdate", "20250101000000Z",
                     "-crl_nextupdate", "20400101000000Z", "-out", str(tmp_path / "crl.pem"))
    assert result.exit_code == 1
    assert message in result.stderr.lower()
    assert counter.read_bytes() == raw
