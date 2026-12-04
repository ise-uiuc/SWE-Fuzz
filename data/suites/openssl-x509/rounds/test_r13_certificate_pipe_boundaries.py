"""Certificate text sections fail when the output descriptor is full."""
import pytest

from test_r1_der_extensions import seq, tlv
from test_r1_x509 import cert, ok
from test_r2_verify import children, pem_der, write_pem
from test_r13_output_limit import limited_output


@pytest.mark.parametrize("shown", ["header", "version", "serial", "signame", "issuer", "validity", "subject", "pubkey", "ids", "extensions", "sigdump"])
def test_certificate_text_sections_to_full_output(run_cli, tmp_path, shown):
    path, _ = cert(run_cli, tmp_path, "sample", "nsComment=Hello" if shown == "extensions" else "")
    outer = children(pem_der(path))
    info = children(outer[0])
    index = len(info) - 1 if info[-1][0] == 0xa3 else len(info)
    if shown == "ids":
        info[index:index] = [tlv(0x81, b"\x00\x12\x34"), tlv(0x82, b"\x04\xf0")]
    outer[0] = seq(*info)
    write_pem(path, seq(*outer))
    fields = ["header", "version", "serial", "signame", "issuer", "validity", "subject", "pubkey", "ids", "extensions", "sigdump", "aux"]
    flags = ",".join("no_" + field for field in fields if field not in (shown, "ids"))
    args = ("x509", "-in", path, "-text", "-noout", "-nameopt", "RFC2253", "-certopt", flags)
    reference = ok(run_cli, *args)
    labels = {"header": "Certificate:\n", "version": "Version: 3 (0x2)\n", "serial": "Serial Number: 1 (0x1)\n",
              "signame": "Signature Algorithm: ED25519\n", "issuer": "Issuer: CN=sample\n",
              "validity": "Not Before: Jan  1 00:00:00 2020 GMT\n", "subject": "Subject: CN=sample\n",
              "pubkey": "Public Key Algorithm: ED25519\n", "ids": "Issuer Unique ID:             12:34\n",
              "extensions": "X509v3 extensions:", "sigdump": "Signature Value:\n", "aux": ""}
    if shown != "aux":
        assert labels[shown] in reference.stdout
    else:
        assert reference.stdout == ""
    output = tmp_path / "limited.txt"
    failed = limited_output(run_cli, output, 0, *args)
    assert (failed.returncode, failed.stderr, output.read_bytes()) == (0, b"", b"")
