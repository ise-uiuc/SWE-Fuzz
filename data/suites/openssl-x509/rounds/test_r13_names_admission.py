"""Legacy name conversion and extension printers with empty string fields."""
import pytest

from test_r1_der_extensions import seq, aset, exp, tlv, OID, CN, utf
from test_r1_x509 import ok
from test_r5_extension_printing import rendered, octet_text


def test_unknown_name_oid_and_multiple_values_in_same_rdn(run_cli, tmp_path):
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(OID, utf("unknown")), seq(CN, utf("Alice")))))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "X509_NAME")
    assert result.stdout == "X509_NAME: CN=Alice+1.2.3.4=unknown\n"


def test_escaped_name_exceeds_legacy_output_limit(run_cli, tmp_path):
    # The encoded name is below X509_NAME_MAX; expanding each control byte
    # to four printable characters exceeds NAME_ONELINE_MAX (1 MiB).
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(CN, tlv(20, b"\x01" * 262144)))))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "X509_NAME")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "X509_NAME: ", "")


@pytest.mark.parametrize("field", ["registration", "item", "authority_text", "authority_url"])
@pytest.mark.parametrize("profession_authority", [False, True])
def test_empty_admission_string_is_printable(run_cli, tmp_path, field, profession_authority):
    naming = seq(tlv(22)) if field == "authority_url" else seq(utf(""))
    authority = exp(0, naming) if profession_authority and field.startswith("authority") else b""
    items = seq(utf("" if field == "item" else "Doctor"))
    registration = tlv(19) if field == "registration" else b""
    profession = seq(authority, items, registration)
    entry_authority = exp(1, naming) if not profession_authority and field.startswith("authority") else b""
    der = seq(seq(seq(entry_authority, seq(profession))))
    text = rendered(run_cli, tmp_path, "x509ExtAdmission", der)
    assert "Entry 1:\n" in text
    assert octet_text(der) not in text
    assert {"registration": "registrationNumber: \n", "item": "Info Entries:\n",
            "authority_text": "namingAuthorityText: \n",
            "authority_url": "namingAuthorityUrl: \n"}[field] in text
    assert "Signature Algorithm: ED25519" in text


@pytest.mark.parametrize("field", [0, 1, 2, 3, 4])
def test_empty_period_sets_print_without_members(run_cli, tmp_path, field):
    der = seq(aset(seq(exp(field, aset()))))
    text = rendered(run_cli, tmp_path, "timeSpecification", der)
    assert "Period:\n" in text
    label = {0: "Daytime bands:", 1: None, 2: None, 3: "Months: ", 4: "Years: "}[field]
    if label:
        assert label in text
    assert octet_text(der) not in text
