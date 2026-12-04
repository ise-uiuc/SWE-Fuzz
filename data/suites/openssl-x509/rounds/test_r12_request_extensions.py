"""Config extensions and -addext merge the existing request attribute."""
import pytest

from test_r1_x509 import key_file, ok
from test_r1_der_extensions import seq, aset, tlv
from test_r2_verify import children


@pytest.mark.parametrize("duplicate", [False, True])
def test_request_extension_attribute_merge(run_cli, tmp_path, duplicate):
    config = tmp_path / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\nreq_extensions=ext\n[dn]\n[ext]\nsubjectAltName=DNS:old.test\n")
    request = tmp_path / "request.der"
    added = "subjectAltName=DNS:new.test" if duplicate else "basicConstraints=CA:FALSE"
    ok(run_cli, "req", "-new", "-config", config, "-key", key_file(tmp_path),
       "-subj", "/CN=merge", "-addext", added, "-outform", "DER", "-out", request)
    attributes = children(children(request.read_bytes())[0])[-1]
    exts = [seq(bytes.fromhex("0603551d11"), tlv(4, seq(tlv(0x82, b"new.test" if duplicate else b"old.test"))))]
    if not duplicate:
        exts.append(seq(bytes.fromhex("0603551d13"), tlv(4, seq())))
    assert attributes == tlv(0xa0, seq(bytes.fromhex("06092a864886f70d01090e"), aset(seq(*exts))))
    result = ok(run_cli, "req", "-inform", "DER", "-in", request, "-verify", "-noout", "-config", config)
    assert result.stdout == "Certificate request self-signature verify OK\n"
    assert result.stderr == ""
