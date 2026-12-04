"""GeneralName choices and embedded strings in extension printers."""
import pytest

from test_r1_x509 import ok
from test_r1_der_extensions import seq, tlv, exp, utf, OID, CN, aset
from test_r2_extension_config import request


OTHER_NAMES = [
    (bytes.fromhex("06082b06010505070809"), 12, "othername: SmtpUTF8Mailbox:"),
    (bytes.fromhex("06082b06010505070805"), 12, "othername: XmppAddr:"),
    (bytes.fromhex("06082b06010505070807"), 22, "othername: SRVName:"),
    (bytes.fromhex("060a2b060104018237140203"), 12, "othername: UPN:"),
    (bytes.fromhex("06082b06010505070808"), 12, "othername: NAIRealm:"),
]


@pytest.mark.parametrize("oid,tag,label", OTHER_NAMES)
@pytest.mark.parametrize("correct", [True, False])
def test_registered_othername_types(run_cli, tmp_path, oid, tag, label, correct):
    name = tlv(0xa0, oid + exp(0, tlv(tag if correct else 4, b"value")))
    result, path = request(run_cli, tmp_path, "subjectAltName=DER:" + seq(name).hex() + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    if correct:
        assert label + "value" in text
    else:
        # i2v rejects the wrong value type and the extension printer falls
        # back to printing its raw DER octets.
        assert label not in text
        assert "Requested Extensions:" in text
        assert "value" in text


@pytest.mark.parametrize("name,expected", [
    (tlv(0xa0, OID + exp(0, tlv(22, b"ia5"))), "othername: 1.2.3.4:ia5"),
    (tlv(0xa0, OID + exp(0, tlv(5))), "othername: 1.2.3.4:<unsupported>"),
    (tlv(0xa0, OID + exp(0, tlv(12, b"a\x00b"))), "othername: 1.2.3.4:<unsupported>"),
    (tlv(0xa3, seq()), "X400Name:<unsupported>"),
    (tlv(0xa5, exp(0, utf("assigner")) + exp(1, utf("party"))), "EdiPartyName:<unsupported>"),
    (tlv(0xa4, seq(aset(seq(CN, utf("Alice"))))), "DirName:/CN=Alice"),
    (tlv(0x81, b"a\x00b"), "0...a.b"),
    (tlv(0x82, b"a\x00b"), "0...a.b"),
    (tlv(0x86, b"a\x00b"), "0...a.b"),
])
def test_generalname_choice_printing(run_cli, tmp_path, name, expected):
    result, path = request(run_cli, tmp_path, "subjectAltName=DER:" + seq(name).hex() + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert expected in text


@pytest.mark.parametrize("flag,expected", [("ext_error", "<Not Supported>"),
                                         ("ext_parse", "UTF8STRING        :custom"),
                                         ("ext_dump", "63 75 73 74 6f 6d")])
def test_unknown_extension_display_modes(run_cli, tmp_path, flag, expected):
    result, path = request(run_cli, tmp_path, "1.2.3.99=ASN1:UTF8:custom\n")
    assert result.exit_code == 0
    text = ok(run_cli, "req", "-in", path, "-text", "-noout", "-reqopt", flag).stdout
    assert expected in text
