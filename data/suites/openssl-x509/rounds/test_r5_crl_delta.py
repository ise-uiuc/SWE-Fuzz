"""Delta CRL consistency checks exposed by the crl command."""
import base64

import pytest

from test_r1_crl import make_crl
from test_r1_x509 import ok
from test_r1_verify import CA_EXT
from test_r2_algorithms import ec_certificate
from test_r2_verify import children
from test_r1_der_extensions import seq, exp, tlv


def alter_crl(path, mutate):
    fields = children(base64.b64decode("".join(path.read_text().splitlines()[1:-1])))
    info = children(fields[0])
    mutate(info)
    fields[0] = seq(*info)
    path.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(seq(*fields)).decode()
                    + "\n-----END X509 CRL-----\n")


def remove_extension(info, oid):
    extensions = children(children(info[-1])[0])
    info[-1] = exp(0, seq(*(e for e in extensions if children(e)[0] != oid)))


@pytest.mark.parametrize("mode,message", [
    ("base_delta", "crl already delta"),
    ("new_delta", "crl already delta"),
    ("base_number", "no crl number"),
    ("new_number", "no crl number"),
    ("issuer", "issuer mismatch"),
    ("akid_absent", "akid mismatch"),
    ("akid_value", "akid mismatch"),
    ("idp_absent", "idp mismatch"),
    ("idp_value", "idp mismatch"),
    ("equal_number", "newer crl not newer"),
    ("smaller_number", "newer crl not newer"),
    ("base_signature", "crl verify failure"),
    ("new_signature", "crl verify failure"),
])
def test_delta_input_consistency(run_cli, tmp_path, mode, message):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    base_extra = ""
    new_extra = ""
    if mode == "base_delta":
        base_extra = "2.5.29.27=critical,ASN1:INTEGER:0\n"
    if mode == "new_delta":
        new_extra = "2.5.29.27=critical,ASN1:INTEGER:1\n"
    if mode.startswith("idp"):
        base_extra = "issuingDistributionPoint=critical,onlyuser:TRUE\n"
        if mode == "idp_value":
            new_extra = "issuingDistributionPoint=critical,onlyCA:TRUE\n"
    base = make_crl(run_cli, tmp_path, root, name="base", extra=base_extra, md="sha256")
    number = "01" if mode == "equal_number" else "00" if mode == "smaller_number" else "02"
    updated = make_crl(run_cli, tmp_path, root, name="updated", extra=new_extra, number=number, md="sha256")
    if mode.endswith("number") and mode in ("base_number", "new_number"):
        alter_crl(base if mode == "base_number" else updated,
                  lambda info: remove_extension(info, bytes.fromhex("0603551d14")))
    elif mode == "issuer":
        alter_crl(updated, lambda info: info.__setitem__(2, seq()))
    elif mode == "akid_absent":
        alter_crl(updated, lambda info: remove_extension(info, bytes.fromhex("0603551d23")))
    elif mode == "akid_value":
        def change_akid(info):
            exts = children(children(info[-1])[0])
            oid = bytes.fromhex("0603551d23")
            exts = [seq(oid, tlv(4, seq(tlv(0x80, bytes(20))))) if children(e)[0] == oid else e for e in exts]
            info[-1] = exp(0, seq(*exts))
        alter_crl(updated, change_akid)
    elif mode.endswith("signature"):
        path = base if mode == "base_signature" else updated
        corrupted = tmp_path / "corrupted.pem"
        ok(run_cli, "crl", "-in", path, "-badsig", "-out", corrupted)
        path.write_bytes(corrupted.read_bytes())
    result = run_cli("crl", "-in", str(base), "-gendelta", str(updated),
                     "-key", str(root[1]), "-out", str(tmp_path / "delta.pem"))
    assert result.exit_code == 1
    assert "Error creating delta CRL" in result.stderr
    assert message in result.stderr.lower()


@pytest.mark.parametrize("new_entry", [False, True])
def test_delta_skips_entries_already_in_base(run_cli, tmp_path, new_entry):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    base = make_crl(run_cli, tmp_path, root, name="base", revoked=True, md="sha256")
    updated = make_crl(run_cli, tmp_path, root, name="updated", revoked=True, number="02", md="sha256")
    if new_entry:
        index = tmp_path / "updated.index"
        index.write_text(index.read_text() + "R\t490101000000Z\t250201000000Z,superseded\t04\tunknown\t/CN=second\n")
        ok(run_cli, "ca", "-config", tmp_path / "updated.cnf", "-gencrl",
           "-crl_lastupdate", "20250201000000Z", "-crl_nextupdate", "20400101000000Z", "-out", updated)
    delta = tmp_path / "delta.pem"
    ok(run_cli, "crl", "-in", base, "-gendelta", updated, "-key", root[1], "-out", delta)
    result = ok(run_cli, "crl", "-in", delta, "-text", "-noout", "-verify", "-CAfile", root[0])
    assert "verify OK" in result.stderr
    assert "Serial Number: 03" not in result.stdout
    lines = [line.strip() for line in result.stdout.splitlines()]
    assert lines[lines.index("X509v3 Delta CRL Indicator: critical") + 1] == "1"
    if new_entry:
        assert "Serial Number: 04" in result.stdout
        assert "Superseded" in result.stdout
        assert "Last Update: Feb  1 00:00:00 2025 GMT" in result.stdout
    else:
        assert "No Revoked Certificates." in result.stdout
