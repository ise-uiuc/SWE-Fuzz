"""A closed downstream pipe makes buffered CLI output fail deterministically."""
import os
import subprocess

import pytest

from test_r1_der_extensions import tlv, seq, aset, OID
from test_r3_printing import csr
from test_r1_x509 import ok
from test_r2_extension_config import request


def closed_pipe(run_cli, *args):
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        # Python ignores SIGPIPE. Preserve that disposition so the command
        # handles EPIPE, as it would when launched by a shell ignoring SIGPIPE.
        return subprocess.run([str(run_cli.binary), *map(str, args)], stdin=subprocess.DEVNULL,
                              stdout=write_fd, stderr=subprocess.PIPE, restore_signals=False,
                              timeout=30)
    finally:
        os.close(write_fd)


@pytest.mark.parametrize("tag,body,code", [
    (4, b"a" * 10000, 0),
    (12, b"a" * 10000, 1),
    (3, b"\x00" + b"\xff" * 10000, 0),
    (4, b"\xff" * 10000, 0),
    (2, b"\x01" * 10000, 1),
    (10, b"\x01" * 10000, 1),
], ids=["printable-octets", "utf8", "bit-dump", "octet-dump", "integer", "enumerated"])
def test_asn1parse_closed_output_pipe(run_cli, tmp_path, tag, body, code):
    path = tmp_path / "value.der"
    path.write_bytes(tlv(tag, body) + tlv(5))
    control = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-dump")
    assert control.stdout.endswith("prim: NULL              \n")
    result = closed_pipe(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-dump")
    assert result.returncode == code
    assert result.stderr == b""


@pytest.mark.parametrize("tag", [12, 19, 20, 18, 22])
def test_request_attribute_print_to_closed_pipe(run_cli, tmp_path, tag):
    path = csr(run_cli, tmp_path, attributes=seq(OID, aset(tlv(tag, b"A" * 10000))))
    control = ok(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout")
    assert "A" * 10000 in control.stdout
    result = closed_pipe(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout")
    assert result.returncode == 0  # req propagates X509_REQ_print_ex's zero.
    assert result.stderr.decode() == control.stderr + "Error printing certificate request\n"


@pytest.mark.parametrize("size", [1, 16, 64, 128, 256, 512, 1024, 2048, 4000, 4096])
@pytest.mark.parametrize("multiple_attributes", [False, True])
def test_request_small_attribute_writes_to_closed_pipe(run_cli, tmp_path, size, multiple_attributes):
    value = tlv(12, b"A" * size)
    count = 16384 // size + 1
    attributes = (seq(OID, aset(value)) * count if multiple_attributes
                  else seq(OID, aset(*([value] * count))))
    path = csr(run_cli, tmp_path, attributes=attributes)
    control = ok(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout")
    assert control.stdout.count("A" * size + "\n") == count
    result = closed_pipe(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout")
    assert result.returncode == 0
    assert result.stderr.decode() == control.stderr + "Error printing certificate request\n"


@pytest.mark.parametrize("kind", ["unknown", "comment", "dns"])
def test_request_extension_output_to_closed_pipe(run_cli, tmp_path, kind):
    extension = {"unknown": "1.2.3.4=DER:" + (b"A" * 10000).hex(),
                 "comment": "nsComment=" + "A" * 10000,
                 "dns": "subjectAltName=DNS:" + "A" * 10000}[kind]
    result, path = request(run_cli, tmp_path, extension + "\n")
    assert result.exit_code == 0, result.stderr
    control = ok(run_cli, "req", "-in", path, "-text", "-noout")
    assert "A" * 10000 in control.stdout
    failed = closed_pipe(run_cli, "req", "-in", path, "-text", "-noout")
    assert failed.returncode == 0
    # Extension printers do not propagate these output errors to req.
    assert failed.stderr.decode() == control.stderr
