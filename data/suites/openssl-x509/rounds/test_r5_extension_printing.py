"""Optional extension fields, multiple entries, and printer fallbacks."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_der_extensions import seq, aset, exp, tlv, utf, OID, CN, DNS, URI, ALGOR
from test_r2_asn1_templates import integer
from test_r3_periods import period


def rendered(run_cli, directory, name, der):
    path, _ = cert(run_cli, directory, "sample", name + "=DER:" + der.hex())
    return ok(run_cli, "x509", "-in", path, "-noout", "-text").stdout


def octet_text(der):
    return "".join(chr(b) if 32 <= b <= 126 or b in (10, 13) else "." for b in der).replace("\r\n", "\n").replace("\r", "\n")


@pytest.mark.parametrize("naming,expected", [
    (seq(CN), "namingAuthorityId: commonName (2.5.4.3)"),
    (seq(utf("Only text")), "namingAuthorityText: Only text"),
    (seq(tlv(22, b"https://authority.test")), "namingAuthorityUrl: https://authority.test"),
])
def test_admission_partial_naming_authority(run_cli, tmp_path, naming, expected):
    profession = seq(exp(0, naming), seq(utf("Doctor"), utf("Lawyer")), seq(CN, OID))
    der = seq(seq(seq(exp(1, naming), seq(profession, profession)), seq(seq())))
    text = rendered(run_cli, tmp_path, "x509ExtAdmission", der)
    assert expected in " ".join(text.split())
    assert "Entry 2:" in text
    assert "Profession Info Entry 2:" in text
    assert "commonName (2.5.4.3)" in text
    assert "Lawyer" in text


@pytest.mark.parametrize("at_profession", [False, True])
def test_admission_empty_naming_authority_fallback(run_cli, tmp_path, at_profession):
    profession = seq(exp(0, seq()), seq(utf("Doctor"))) if at_profession else seq(seq(utf("Doctor")))
    entry = seq(seq(profession)) if at_profession else seq(exp(1, seq()), seq(profession))
    der = seq(seq(entry))
    text = rendered(run_cli, tmp_path, "x509ExtAdmission", der)
    assert "Entry 1:" in text
    assert octet_text(der) in text
    assert "namingAuthority:" not in text


@pytest.mark.parametrize("hash_value,parameters,expected", [
    (None, None, "Names:"),
    (tlv(3, b"\x00\xab"), None, "Hash Value: AB"),
    (tlv(3, b"\x00\xab"), integer(42), "Parameter: 2A"),
    (b"", None, "Hash Value: "),
])
def test_attribute_descriptor_pointer_hash(run_cli, tmp_path, hash_value, parameters, expected):
    algorithm = seq(OID, *([parameters] if parameters is not None else []))
    if hash_value is None:
        pointer = seq(seq(URI))
    else:
        pointer = seq(seq(URI), seq(algorithm, *([hash_value] if hash_value else [])))
    der = seq(OID, tlv(4), tlv(0x80), tlv(0x81), seq(OID, pointer))
    text = rendered(run_cli, tmp_path, "attributeDescriptor", der)
    assert "Identifier: 1.2.3.4" in text
    assert expected in " ".join(text.split())
    if hash_value == b"":
        assert octet_text(der) in text


def test_role_locator_without_serial_and_multiple_entries(run_cli, tmp_path):
    entry = seq(exp(0, DNS), exp(1, URI), tlv(0xa3, URI + DNS))
    text = rendered(run_cli, tmp_path, "roleSpecCertIdentifier", seq(entry, entry))
    assert "Role Specification Certificate Identifier #2:" in text
    assert text.count("Role Certificate Locator:") == 2
    assert "Role Certificate Serial Number:" not in text
    assert "Role Certificate Issuer: URI:https://example.test" in text


@pytest.mark.parametrize("digest_type,label", [(0, "Public Key"), (1, "Public Key Certificate"), (7, None)])
@pytest.mark.parametrize("algorithm", [ALGOR, seq(OID)])
def test_target_certificate_optional_fields(run_cli, tmp_path, digest_type, label, algorithm):
    issuer_serial = seq(seq(DNS), integer(-42))
    digest = seq(tlv(10, bytes([digest_type])), algorithm, tlv(3, b"\x00\x01"))
    targets = seq(exp(0, DNS), exp(1, URI), tlv(0xa2, issuer_serial + digest))
    text = rendered(run_cli, tmp_path, "targetInformation", seq(targets, targets))
    assert "Issuer Serial: -2A" in text
    assert "Issuer UID: <none>" in text
    if label:
        assert "Digest Type: " + label + "\n" in text
    else:
        assert "Digest Type:" not in text
    assert "Signature Algorithm: " + ("1.2.3.4" if algorithm == seq(OID) else "sha256") in text


def test_target_digest_integer_overflow_stops_digest_printing(run_cli, tmp_path):
    digest = seq(tlv(10, b"\x00\x80" + bytes(7)), ALGOR, tlv(3, b"\x00\x01"))
    issuer_serial = seq(seq(DNS), integer(42))
    der = seq(seq(tlv(0xa2, issuer_serial + digest)))
    text = rendered(run_cli, tmp_path, "targetInformation", der)
    assert "Issuer Serial: 2A" in text
    assert "Certificate Digest Info:\n\n\n" in text
    assert "Signature Algorithm: sha256" not in text
    assert "Digest Type:" not in text


@pytest.mark.parametrize("oid,value,expected", [
    (CN, tlv(1, b"\x00"), "FALSE"),
    (CN, CN, "2.5.4.3 (commonName)"),
    (OID, tlv(21, b"\x01\xff"), "01:FF"),
    (OID, tlv(25, b"graphic"), "graphic"),
    (OID, tlv(23, b"300101000000Z"), "300101000000Z"),
    (OID, tlv(24, b"20300101000000Z"), "20300101000000Z"),
    (OID, tlv(10, b"\xff"), "-1"),
    (OID, tlv(10, b"\x00\x80" + bytes(7)), "80:00:00:00:00:00:00:00"),
])
def test_directory_attribute_additional_types(run_cli, tmp_path, oid, value, expected):
    text = rendered(run_cli, tmp_path, "subjectDirectoryAttributes", seq(seq(oid, aset(value))))
    assert expected in text


@pytest.mark.parametrize("placement", ["directory", "mapping_local", "mapping_remote", "allowed"])
def test_attribute_bad_distinguished_name_fallback(run_cli, tmp_path, placement):
    member = bytes.fromhex("060355041f")
    invalid_dn = seq(integer(1))
    attribute = seq(member, aset(invalid_dn))
    if placement == "directory":
        name, der = "subjectDirectoryAttributes", seq(attribute)
    elif placement == "allowed":
        name, der = "allowedAttributeAssignments", aset(seq(tlv(0xa0, tlv(0xa1, member + aset(invalid_dn))), exp(1, DNS)))
    else:
        bad, good = member + invalid_dn, OID + utf("Good")
        local, remote = (bad, good) if placement == "mapping_local" else (good, bad)
        name, der = "attributeMappings", aset(tlv(0xa1, tlv(0xa0, local) + tlv(0xa1, remote)))
    text = rendered(run_cli, tmp_path, name, der)
    assert "(COULD NOT DECODE DISTINGUISHED NAME)" in text
    assert octet_text(der) in text


@pytest.mark.parametrize("ordinal", range(1, 6))
def test_time_named_day_integer_choice_fallback(run_cli, tmp_path, ordinal):
    der = period(exp(1, exp(ordinal, aset(tlv(10, b"\x01")))))
    text = rendered(run_cli, tmp_path, "timeSpecification", der)
    label = ["FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH"][ordinal - 1]
    assert "Days: " + label + " " in text
    assert octet_text(der) in text
