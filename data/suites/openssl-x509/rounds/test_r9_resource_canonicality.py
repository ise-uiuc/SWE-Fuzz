"""Reject noncanonical RFC 3779 resources carried in signed certificates."""
import pytest

from test_r1_der_extensions import seq, tlv, exp
from test_r2_asn1_templates import integer
from test_r1_verify import chain, verify


def as_resources(*entries):
    return seq(exp(0, seq(*entries)))


def as_range(low, high):
    return seq(integer(low), integer(high))


def bits(raw):
    return tlv(3, b"\x00" + bytes.fromhex(raw))


def ip_family(*entries, afi=b"\x00\x01"):
    return seq(tlv(4, afi), seq(*entries))


def ip_range(low, high):
    return seq(bits(low), bits(high))


@pytest.mark.parametrize("der", [
    as_resources(),
    as_resources(integer(1), integer(2)),
    as_resources(as_range(1, 10), as_range(5, 20)),
    as_resources(as_range(10, 5), integer(20)),
    as_resources(integer(1), as_range(10, 5)),
    as_resources(as_range(1, 10), integer(10)),
    as_resources(integer(1), integer(1)),
])
def test_as_identifier_noncanonical_lists(run_cli, tmp_path, der):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="sbgp-autonomousSysNum=DER:" + der.hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == 2
    assert "error 41 at 0 depth lookup: invalid or inconsistent certificate extension\n" in result.stderr


@pytest.mark.parametrize("der", [
    seq(ip_family(bits("c00002")), ip_family(bits("c00002"))),
    seq(ip_family(bits("0000"), afi=b"\x00\x02"), ip_family(bits("c00002"))),
    seq(ip_family(bits("c00002"), afi=b"\x00"), ip_family(bits("c63364"))),
    seq(ip_family(bits("c00002")), ip_family(bits("c63364"), afi=b"\x00")),
    seq(ip_family(bits("c00002"), afi=b"\x00")),
    seq(ip_family(bits("c0000201"), bits("c0000202"))),
    seq(ip_family(bits("c0000202"), bits("c0000201"))),
    seq(ip_family(ip_range("c000020a", "c0000205"), bits("c6336401"))),
    seq(ip_family(bits("c0000201"), ip_range("c633640a", "c6336405"))),
    seq(ip_family(ip_range("c0000200", "c00002ff"), bits("c6336401"))),
    seq(ip_family(ip_range("c0000201", "c0000209"), bits("c0000205"))),
    seq(ip_family(bits("0000000000"), bits("c0000201"))),
    seq(ip_family(bits("c0000201"), bits("0000000000"))),
    seq(ip_family(bits("c00002"), afi=b"\x00\x01\x01\x00")),
    seq(ip_family(bits("c00002"), afi=b"\x00\x01\x01\x00"), ip_family(bits("c63364"))),
    seq(ip_family(bits("c00002")), ip_family(bits("c63364"), afi=b"\x00\x01\x01\x00")),
    seq(ip_family(ip_range("0000000000", "c0000201"))),
    seq(ip_family(ip_range("c0000201", "0000000000"))),
    seq(ip_family(ip_range("c000020a", "c0000205"))),
    seq(ip_family(ip_range("c0000200", "c00002ff"))),
])
def test_ip_address_noncanonical_lists(run_cli, tmp_path, der):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="sbgp-ipAddrBlock=DER:" + der.hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == 2
    assert "error 41 at 0 depth lookup: invalid or inconsistent certificate extension\n" in result.stderr


def test_ip_canonicality_subtracts_across_zero_octets(run_cli, tmp_path):
    # The second address starts on an octet boundary. Checking adjacency
    # borrows through its zero final octet before comparing with the first.
    der = seq(ip_family(bits("c0000201"), bits("c6336400")))
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="sbgp-ipAddrBlock=DER:" + der.hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == 2
    assert "error 46 at 1 depth lookup: RFC 3779 resource not subset of parent's resources\n" in result.stderr
