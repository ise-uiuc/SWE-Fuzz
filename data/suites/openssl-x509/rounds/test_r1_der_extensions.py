"""DER-only extension syntaxes, encoded from their ASN.1 definitions."""
import pytest

from test_r1_x509 import cert, key_file, ok


def tlv(tag, content=b""):
    size = len(content)
    if size < 128:
        length = bytes([size])
    else:
        raw = size.to_bytes((size.bit_length() + 7) // 8, "big")
        length = bytes([128 + len(raw)]) + raw
    return bytes([tag]) + length + content


def seq(*values):
    return tlv(0x30, b"".join(values))


def aset(*values):
    return tlv(0x31, b"".join(sorted(values)))


def integer(value):
    raw = value.to_bytes(max(1, (value.bit_length() + 8) // 8), "big", signed=True)
    return tlv(2, raw)


def utf(value):
    return tlv(12, value.encode())


def exp(tag, content):
    return tlv(0xa0 + tag, content)


OID = bytes.fromhex("06032a0304")  # 1.2.3.4
CN = bytes.fromhex("0603550403")
DNS = tlv(0x82, b"example.test")
URI = tlv(0x86, b"https://example.test")
ALGOR = seq(bytes.fromhex("0609608648016503040201"), tlv(5))
DN = seq(aset(seq(CN, utf("Alice"))))
ISSUER_SERIAL = seq(seq(DNS), integer(42), tlv(3, b"\x00\x80"))
NAMING = seq(OID, tlv(22, b"https://example.test"), utf("Authority"))
PPID = seq(OID, utf("Privilege syntax"))
PROFESSION = seq(exp(0, NAMING), seq(utf("Doctor")), seq(OID), tlv(19, b"Reg42"), tlv(4, b"\x01\xab"))
ADMISSION = seq(DNS, seq(seq(exp(0, DNS), exp(1, NAMING), seq(PROFESSION))))
SIMPLE_ADMISSION = seq(seq(seq(seq(seq(seq(utf("Doctor")))))))
OBJECT_DIGEST = seq(tlv(10, b"\x02"), OID, ALGOR, tlv(3, b"\x00\xab"))
TARGET_CERT = seq(seq(tlv(0xa2, ISSUER_SERIAL + DNS + OBJECT_DIGEST)))


EXTENSIONS = [
    ("ac-auditIdentity", tlv(4, b"\x01\x02\xab"), "01:02:AB"),
    ("issuedOnBehalfOf", DNS, "DNS:example.test"),
    ("acceptableCertPolicies", seq(OID), "1.2.3.4"),
    ("acceptablePrivPolicies", seq(OID), "1.2.3.4"),
    ("authorityAttributeIdentifier", seq(ISSUER_SERIAL), "Issuer Serial: 2A"),
    ("authorityAttributeIdentifier", seq(seq(seq(DNS), integer(42))), "Issuer UID: <none>"),
    ("roleSpecCertIdentifier", seq(seq(exp(0, DNS), exp(1, DNS))), "Role Name: DNS:example.test"),
    ("roleSpecCertIdentifier", seq(seq(exp(0, DNS), exp(1, DNS), tlv(0x82, b"\x2a"), tlv(0xa3, URI))), "Role Certificate Locator:"),
    ("attributeDescriptor", seq(OID, tlv(4, b"UTF8 syntax"), tlv(0x80, b"Name"), tlv(0x81, b"Description"), PPID), "Description: Description"),
    ("attributeDescriptor", seq(OID, tlv(4, b"Syntax"), seq(OID, seq(seq(URI), seq(ALGOR, tlv(3, b"\x00\xab"))))), "Hash Value: AB"),
    ("userNotice", seq(seq(seq(utf("Organization"), seq(integer(1), integer(2))), utf("Notice")), seq(utf("Second"))), "Numbers: 1, 2"),
    ("userNotice", seq(seq()), "User Notices:"),
    ("attributeMappings", aset(tlv(0xa0, tlv(0x80, b"\x2a\x03\x04") + tlv(0x81, b"\x55\x04\x03"))), "1.2.3.4 == commonName"),
    ("attributeMappings", aset(tlv(0xa1, tlv(0xa0, OID + utf("one")) + tlv(0xa1, OID + utf("two")))), "1.2.3.4:one == 1.2.3.4:two"),
    ("allowedAttributeAssignments", aset(seq(tlv(0xa0, tlv(0x80, b"\x2a\x03\x04") + tlv(0xa1, OID + aset(utf("Value")))), exp(1, DNS))), "Holder Domain: DNS:example.test"),
    ("subjectDirectoryAttributes", seq(seq(CN, aset(utf("Alice"), tlv(1, b"\xff"), tlv(5), integer(42), tlv(10, b"\x02"), OID))), "TRUE"),
    ("subjectDirectoryAttributes", seq(seq(OID, aset(tlv(3, b"\x00\xab"), tlv(4, b"\x01\x02"), seq(integer(1)), aset(integer(2))))), "INTEGER           :01"),
    ("subjectDirectoryAttributes", seq(seq(OID, aset(tlv(7, b"descriptor"), tlv(9, b""), tlv(18, b"123"), tlv(19, b"Printable"), tlv(20, b"Teletex"), tlv(22, b"IA5"), tlv(26, b"Visible"), tlv(27, b"General"), tlv(30, b"\x00A")))), "<Unsupported tag 30>"),
    ("subjectDirectoryAttributes", seq(seq(OID, aset())), "<No Values>"),
    ("subjectDirectoryAttributes", seq(seq(bytes.fromhex("060355041f"), aset(DN))), "CN=Alice"),
    ("x509ExtAdmission", ADMISSION, "registrationNumber: Reg42"),
    ("x509ExtAdmission", SIMPLE_ADMISSION, "Doctor"),
    ("targetInformation", seq(seq(exp(0, DNS), exp(1, URI))), "example.test"),
    ("targetInformation", TARGET_CERT, "Issuer Serial: 2A"),
]


@pytest.mark.parametrize("name,der,expected", EXTENSIONS)
def test_der_extension_printers(run_cli, tmp_path, name, der, expected):
    path, _ = cert(run_cli, tmp_path, "sample", name + "=DER:" + der.hex())
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert expected in result.stdout


@pytest.mark.parametrize("name", ["singleUse", "groupAC", "sOAIdentifier", "noAssertion", "indirectIssuer", "noRevAvail"])
def test_null_marker_extensions(run_cli, tmp_path, name):
    path, _ = cert(run_cli, tmp_path, "sample", name + "=ignored")
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert "NULL" in result.stdout
    parsed = ok(run_cli, "asn1parse", "-in", path)
    assert "[HEX DUMP]:0500" in parsed.stdout


ABS_START = exp(0, tlv(24, b"20200101000000Z"))
ABS_END = exp(1, tlv(24, b"20490101000000Z"))
DAY = seq(exp(0, integer(9)), exp(1, integer(30)), exp(2, integer(15)))
TIME_SPECS = [
    (seq(seq(ABS_START, ABS_END), tlv(1, b"\xff"), integer(-5)), "Timezone: UTC-05:00"),
    (seq(seq(ABS_START)), "Any time after Jan  1 00:00:00 2020 GMT"),
    (seq(seq(ABS_END)), "Any time until Jan  1 00:00:00 2049 GMT"),
    (seq(seq()), "INVALID (EMPTY)"),
    (seq(aset(seq(exp(0, aset(seq(exp(0, DAY), exp(1, DAY)), seq())), exp(1, aset(*(integer(i) for i in range(1, 8)))), exp(2, tlv(5)), exp(3, aset(*(integer(i) for i in range(1, 13)))), exp(4, aset(integer(2030), integer(2031)))))), "Months: JAN, FEB, MAR, APR, MAY, JUN, JUL, AUG, SEP, OCT, NOV, DEC"),
    (seq(aset(seq(exp(1, tlv(3, b"\x01\xfe")), exp(2, tlv(3, b"\x03\xf8")), exp(3, tlv(3, b"\x04\xff\xf0"))))), "Weeks: first, second, third, fourth, final"),
    (seq(aset(seq(exp(1, aset(integer(15), integer(20))), exp(3, tlv(5))))), "Days of the month: 15, 20"),
    (seq(aset(seq(exp(1, aset(integer(1))), exp(2, aset(integer(5), integer(6))), exp(4, aset(integer(2030)))))), "Weeks of the year: 5, 6"),
    (seq(aset(seq(exp(1, aset(integer(100))), exp(4, aset(integer(2030)))))), "Days of the year: 100"),
]
TIME_SPECS += [(seq(aset(seq(exp(1, exp(i, tlv(3, b"\x01\x82")))))), label + " SUN, SAT")
               for i, label in enumerate(["FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH"], 1)]


@pytest.mark.parametrize("der,expected", TIME_SPECS)
def test_time_specification_printer(run_cli, tmp_path, der, expected):
    path, _ = cert(run_cli, tmp_path, "sample", "timeSpecification=DER:" + der.hex())
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert expected in result.stdout


@pytest.mark.parametrize("value,expected", [("authority:TRUE,pathlen:2", "authority:TRUE, pathlen:2"), ("authority:FALSE", "authority:FALSE")])
def test_basic_attribute_constraints(run_cli, tmp_path, value, expected):
    path, _ = cert(run_cli, tmp_path, "sample", "basicAttConstraints=" + value)
    assert expected in ok(run_cli, "x509", "-in", path, "-text", "-noout").stdout


def test_policy_qualifiers_from_sections(run_cli, tmp_path):
    config = ("certificatePolicies=ia5org,@policy\n[policy]\npolicyIdentifier=1.2.3.4\n"
              "CPS.1=https://example.test/cps\nuserNotice.1=@notice\n[notice]\n"
              "organization=Example\nnoticeNumbers=1,2,42\nexplicitText=UTF8:Notice text\n")
    path, _ = cert(run_cli, tmp_path, "sample", config)
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert "CPS: https://example.test/cps" in result.stdout
    assert "Numbers: 1, 2, 42" in result.stdout
    assert "Explicit Text: Notice text" in result.stdout
