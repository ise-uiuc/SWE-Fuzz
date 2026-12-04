"""X509v3 text codecs report failures from a closed downstream pipe."""
import pytest

from test_r1_der_extensions import seq, aset, exp, tlv, utf, OID, CN, DNS, URI
from test_r1_x509 import cert, ok
from test_r2_asn1_templates import integer
from test_r12_output_pipe import closed_pipe


@pytest.mark.parametrize("field", ["days", "weeks", "months", "years", "bands"])
@pytest.mark.parametrize("count", [1500, 2000])
def test_period_list_output_failure(run_cli, tmp_path, field, count):
    if field == "days":
        contents = exp(1, aset(*([integer(1)] * count))) + exp(2, tlv(5))
        marker = "SUN"
    elif field == "weeks":
        contents = exp(2, aset(*([integer(42)] * count))) + exp(3, tlv(5))
        marker = "42"
    elif field == "months":
        contents = exp(3, aset(*([integer(1)] * count)))
        marker = "JAN"
    elif field == "years":
        contents = exp(4, aset(*([integer(2030)] * count)))
        marker = "2030"
    else:
        contents = exp(0, aset(*([seq()] * count)))
        marker = "00:00:00 - 23:59:59"
    der = seq(aset(seq(contents)))
    path, _ = cert(run_cli, tmp_path, "sample", "timeSpecification=DER:" + der.hex())
    control = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    assert control.stdout.count(marker) == count
    failed = closed_pipe(run_cli, "x509", "-in", path, "-noout", "-text")
    assert (failed.returncode, failed.stderr) == (0, b"")


@pytest.mark.parametrize("field", ["registration", "authority_text", "authority_url", "items", "oids", "entries"])
def test_admission_output_failure(run_cli, tmp_path, field):
    long_value = b"A" * 10000
    naming = seq(OID, tlv(22, long_value if field == "authority_url" else b"https://authority.test"),
                 tlv(12, long_value if field == "authority_text" else b"Authority"))
    profession = seq(exp(0, naming),
                     seq(*([utf("Doctor")] * (1000 if field == "items" else 1))),
                     seq(*([OID] * (1000 if field == "oids" else 1))),
                     tlv(19, long_value if field == "registration" else b"Reg42"))
    entry = seq(exp(0, DNS), exp(1, naming), seq(profession))
    der = seq(DNS, seq(*([entry] * (100 if field == "entries" else 1))))
    path, _ = cert(run_cli, tmp_path, "sample", "x509ExtAdmission=DER:" + der.hex())
    control = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    if field in ("registration", "authority_text", "authority_url"):
        assert "A" * 10000 in control.stdout
    elif field == "items":
        assert control.stdout.count("Doctor\n") == 1000
    elif field == "oids":
        assert control.stdout.count("(1.2.3.4)\n") == 1002
    else:
        assert "Entry 100:\n" in control.stdout
    failed = closed_pipe(run_cli, "x509", "-in", path, "-noout", "-text")
    assert (failed.returncode, failed.stderr) == (0, b"")


@pytest.mark.parametrize("field", ["organization", "numbers", "explicit", "notices"])
def test_user_notice_output_failure(run_cli, tmp_path, field):
    ref = seq(utf("A" * 10000 if field == "organization" else "Organization"),
              seq(*([integer(42)] * (2000 if field == "numbers" else 1))))
    notice = seq(ref, utf("A" * 10000 if field == "explicit" else "Notice"))
    der = seq(*([notice] * (200 if field == "notices" else 1)))
    path, _ = cert(run_cli, tmp_path, "sample", "userNotice=DER:" + der.hex())
    control = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    if field in ("organization", "explicit"):
        assert "A" * 10000 in control.stdout
    elif field == "numbers":
        assert "Numbers: " + ", ".join(["42"] * 2000) in control.stdout
    else:
        assert control.stdout.count("Explicit Text: Notice") == 200
    failed = closed_pipe(run_cli, "x509", "-in", path, "-noout", "-text")
    assert (failed.returncode, failed.stderr) == (0, b"")


@pytest.mark.parametrize("oid", [OID, CN], ids=["unknown", "known"])
@pytest.mark.parametrize("tag", [2, 4, 12, 30])
def test_subject_directory_attribute_output_failure(run_cli, tmp_path, oid, tag):
    value = {2: integer(42), 4: tlv(4, b"ABCD"), 12: utf("value"), 30: tlv(30, b"\x00A")}[tag]
    der = seq(*([seq(oid, aset(value))] * 500))
    path, _ = cert(run_cli, tmp_path, "sample", "subjectDirectoryAttributes=DER:" + der.hex())
    control = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    marker = {2: "2A\n", 4: "41:42:43:44\n", 12: "value\n", 30: "<Unsupported tag 30>\n"}[tag]
    assert control.stdout.count(marker) == 500
    failed = closed_pipe(run_cli, "x509", "-in", path, "-noout", "-text")
    assert failed.returncode == 0
    if tag == 2:
        assert b"asn1_string_get_int64:wrong integer type:" in failed.stderr
    else:
        assert failed.stderr == b""


from test_r1_der_extensions import EXTENSIONS
from test_r13_output_limit import limited_output


@pytest.mark.parametrize("name,der,expected", EXTENSIONS, ids=[str(i) for i in range(len(EXTENSIONS))])
def test_extension_printer_full_output_descriptor(run_cli, tmp_path, name, der, expected):
    path, _ = cert(run_cli, tmp_path, "sample", name + "=DER:" + der.hex())
    flags = "no_header,no_version,no_serial,no_signame,no_validity,no_subject,no_issuer,no_pubkey,no_sigdump,no_aux"
    args = ("x509", "-in", path, "-noout", "-text", "-certopt", flags)
    control = ok(run_cli, *args)
    assert expected in control.stdout
    lines = control.stdout.splitlines(keepends=True)
    assert lines[0] == "        X509v3 extensions:\n"
    assert lines[1].endswith(": \n")
    # Fill the file with exactly the extension heading; the codec's first
    # checked content write then fails, as does its raw-value fallback.
    prefix = (lines[0] + lines[1]).encode()
    output = tmp_path / "limited.txt"
    failed = limited_output(run_cli, output, len(prefix), *args)
    assert output.read_bytes() == prefix
    assert (failed.returncode, failed.stderr) == (0, b"")
