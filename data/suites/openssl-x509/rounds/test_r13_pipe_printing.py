"""Real downstream pipe failures in ASN.1 template and certificate printing."""
import pytest

from test_r1_der_extensions import seq, aset, tlv, OID, CN, utf
from test_r1_x509 import cert, ok
from test_r2_asn1_templates import integer
from test_r2_verify import children, pem_der, write_pem
from test_r12_output_pipe import closed_pipe


@pytest.mark.parametrize("item,der,expected", [
    ("ASN1_UTF8STRING", utf("A" * 10000), "ASN1_UTF8STRING: " + "A" * 10000 + "\n"),
    ("ASN1_INTEGER", tlv(2, b"\x01" * 10000), None),
    ("ASN1_ENUMERATED", tlv(10, b"\x01" * 10000), "ASN1_ENUMERATED: "),
    ("ASN1_OCTET_STRING", tlv(4, b"A" * 10000), None),
    ("ASN1_BIT_STRING", tlv(3, b"\x00" + b"A" * 10000), None),
    ("ASN1_SEQUENCE", seq(*([integer(1)] * 400)), None),
    ("ASN1_ANY", seq(*([integer(1)] * 400)), None),
    ("X509_NAME", seq(aset(seq(CN, utf("A" * 10000)))), "X509_NAME: CN=" + "A" * 10000 + "\n"),
], ids=["utf8", "integer", "enum", "octets", "bits", "sequence", "any", "name"])
def test_template_large_value_closed_pipe(run_cli, tmp_path, item, der, expected):
    path = tmp_path / "item.der"
    path.write_bytes(der)
    control = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", item)
    if expected is not None:
        assert control.stdout == expected
    elif item in ("ASN1_INTEGER", "ASN1_ENUMERATED"):
        assert control.stdout == item + ": 0x" + "01" * 10000 + "\n"
    elif item in ("ASN1_SEQUENCE", "ASN1_ANY"):
        assert control.stdout.count("prim: INTEGER           :01\n") == 400
    else:
        assert control.stdout.startswith(item + ": ")
        assert control.stdout.count("41 41 41 41") == 4 * (10000 // 16)
    failed = closed_pipe(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", item)
    # asn1parse does not propagate ASN1_item_print's return value.
    assert (failed.returncode, failed.stderr) == (0, b"")


@pytest.mark.parametrize("tag", [1, 2, 4, 5, 6, 12])
@pytest.mark.parametrize("count", [200, 400])
def test_sequence_of_any_values_closed_pipe(run_cli, tmp_path, tag, count):
    value = {1: tlv(1, b"\xff"), 2: integer(42), 4: tlv(4, b"A" * 32),
             5: tlv(5), 6: OID, 12: utf("A" * 32)}[tag]
    path = tmp_path / "values.der"
    path.write_bytes(seq(*([value] * count)))
    control = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "ASN1_SEQUENCE_ANY")
    marker = {1: "BOOLEAN:TRUE\n", 2: "INTEGER:42\n", 4: "OCTET STRING:",
              5: "NULL\n", 6: "OBJECT:undefined (1.2.3.4)\n", 12: "UTF8STRING:" + "A" * 32 + "\n"}[tag]
    assert control.stdout.count(marker) == count
    failed = closed_pipe(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "ASN1_SEQUENCE_ANY")
    assert (failed.returncode, failed.stderr) == (0, b"")


@pytest.mark.parametrize("field", ["serial", "issuer", "subject", "issuer_uid", "subject_uid", "signature"])
def test_certificate_text_closed_pipe(run_cli, tmp_path, field):
    path, _ = cert(run_cli, tmp_path, "sample")
    outer = children(pem_der(path))
    info = children(outer[0])
    if field == "serial":
        info[1] = tlv(2, b"\x01" * 4000)
    elif field in ("issuer", "subject"):
        info[3 if field == "issuer" else 5] = seq(aset(seq(CN, utf("A" * 10000))))
    elif field in ("issuer_uid", "subject_uid"):
        index = len(info) - 1 if info[-1][0] == 0xa3 else len(info)
        info.insert(index, tlv(0x81 if field == "issuer_uid" else 0x82, b"\x00" + b"A" * 4000))
    else:
        outer[2] = tlv(3, b"\x00" + b"A" * 4000)
    outer[0] = seq(*info)
    write_pem(path, seq(*outer))
    control = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    if field in ("issuer", "subject"):
        assert "CN=" + "A" * 10000 + "\n" in control.stdout
    else:
        assert ("01:01:01:01" if field == "serial" else "41:41:41:41") in control.stdout
    failed = closed_pipe(run_cli, "x509", "-in", path, "-noout", "-text")
    assert (failed.returncode, failed.stderr) == (0, b"")
