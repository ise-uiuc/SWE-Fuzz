"""Periodic attribute extension choices and overflow handling via x509."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_der_extensions import seq, aset, exp, tlv
from test_r2_asn1_templates import integer


def period(*fields):
    return seq(aset(seq(*fields)))


def ints(*values):
    return aset(*(integer(i) for i in values))


@pytest.mark.parametrize("der,expected", [
    (period(), "Period:\n"),
    (seq(aset(seq(), seq(exp(3, tlv(5))))), "Months: ALL"),
    (period(exp(1, ints(1, 2, 3, 4, 5, 6, 7)), exp(2, tlv(5))), "Days of the week: SUN, MON, TUE, WED, THU, FRI, SAT"),
    (period(exp(1, ints(5, 9))), "5, 9"),
    (period(exp(2, ints(1, 2)), exp(3, tlv(5))), "Weeks of the month: 1, 2"),
    (period(exp(2, ints(3, 4))), "3, 4"),
    (period(exp(3, tlv(3, b"\x04\x80\x10"))), "Months: JAN, DEC"),
    (period(exp(1, tlv(3, b"\x01\x40"))), "Days: MON"),
    (period(exp(2, tlv(3, b"\x03\x08"))), "Weeks: final"),
    (period(exp(0, aset(seq(exp(0, seq(exp(0, integer(6)))))))), "06:00:00 - 23:59:59"),
    (period(exp(0, aset(seq(exp(1, seq(exp(0, integer(18)), exp(1, integer(45)))))))), "00:00:00 - 18:45:00"),
    (period(exp(4, ints(-1, 0, 1))), "Years: 0000, 0001, -001"),
])
def test_periodic_choices(run_cli, tmp_path, der, expected):
    path, _ = cert(run_cli, tmp_path, "sample", "timeSpecification=DER:" + der.hex())
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert expected in result.stdout


OVERFLOW = integer(2**63)


@pytest.mark.parametrize("der,prefix", [
    (period(exp(1, aset(OVERFLOW))), "Period:"),
    (period(exp(2, aset(OVERFLOW))), "Period:"),
    (period(exp(3, aset(OVERFLOW))), "Months: "),
    (period(exp(4, aset(OVERFLOW))), "Years: "),
    (period(exp(1, ints(8)), exp(2, tlv(5))), "Days of the week: "),
    (period(exp(3, ints(13))), "Months: "),
    (period(exp(0, aset(seq(exp(0, seq()))))), "Daytime bands:"),
    (period(exp(0, aset(seq(exp(0, seq(exp(0, OVERFLOW))))))), "Daytime bands:"),
    (period(exp(0, aset(seq(exp(0, seq(exp(0, integer(1)), exp(1, OVERFLOW))))))), "Daytime bands:"),
    (period(exp(0, aset(seq(exp(1, seq(exp(0, integer(1)), exp(2, OVERFLOW))))))), "Daytime bands:"),
    (seq(aset(), tlv(1, b"\x00"), OVERFLOW), "Time Specification:"),
])
def test_period_overflow_falls_back_to_octets(run_cli, tmp_path, der, prefix):
    path, _ = cert(run_cli, tmp_path, "sample", "timeSpecification=DER:" + der.hex())
    text = ok(run_cli, "x509", "-in", path, "-text", "-noout").stdout
    assert prefix in text
    # ASN1_STRING_print renders nonprintable DER octets as dots.
    raw = "".join(chr(i) if 32 <= i <= 126 or i in (10, 13) else "." for i in der)
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    assert raw in text
