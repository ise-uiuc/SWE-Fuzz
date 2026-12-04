"""RFC 3779 resource validation at each level of signed certificate chains."""
import pytest

from test_r1_verify import chain, verify


@pytest.mark.parametrize("kind,root,middle,leaf,code,depth", [
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:inherit,RDI:inherit", "AS:10,RDI:20", 0, None),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:10-20,RDI:inherit", "AS:inherit,RDI:10", 0, None),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:inherit,RDI:10-20", "AS:10,RDI:inherit", 0, None),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:inherit,RDI:inherit", "AS:101", 2, 2),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:inherit,RDI:inherit", "RDI:101", 2, 2),
    ("sbgp-autonomousSysNum", "AS:1-100", "AS:inherit,RDI:inherit", "RDI:10", 2, 2),
    ("sbgp-autonomousSysNum", "RDI:1-100", "AS:inherit,RDI:inherit", "AS:10", 2, 2),
    ("sbgp-autonomousSysNum", "AS:inherit,RDI:1-100", "AS:inherit,RDI:inherit", "AS:inherit,RDI:10", 2, 3),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:inherit", "AS:inherit,RDI:inherit", "AS:10,RDI:inherit", 2, 3),
    ("sbgp-ipAddrBlock", "IPv4:192.0.2.0/24", "IPv4:inherit", "IPv4:192.0.2.1/32", 0, None),
    ("sbgp-ipAddrBlock", "IPv4:192.0.2.0/24", "IPv4:inherit", "IPv4:198.51.100.1/32", 2, 2),
    ("sbgp-ipAddrBlock", "IPv4:192.0.2.0/24,IPv6:2001:db8::/32", "IPv4:inherit,IPv6:inherit", "IPv4:192.0.2.1/32,IPv6:2001:db8::1/128", 0, None),
    ("sbgp-ipAddrBlock", "IPv4:inherit,IPv6:2001:db8::/32", "IPv4:inherit,IPv6:inherit", "IPv4:inherit,IPv6:2001:db8::1/128", 2, 3),
    ("sbgp-ipAddrBlock", "IPv4:192.0.2.0/24,IPv6:inherit", "IPv4:inherit,IPv6:inherit", "IPv4:192.0.2.1/32,IPv6:inherit", 2, 3),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:10-20,RDI:10-20", "AS:10,RDI:20", 0, None),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:10-20,RDI:10-20", "AS:15-16,RDI:15-16", 0, None),
])
def test_resource_inheritance_and_root_limits(run_cli, tmp_path, kind, root, middle, leaf, code, depth):
    root_cert, middle_cert, leaf_cert = chain(run_cli, tmp_path,
        root_extra=kind + "=" + root + "\n", middle_extra=kind + "=" + middle + "\n",
        leaf_extra=kind + "=" + leaf + "\n")
    result = verify(run_cli, root_cert, middle_cert, leaf_cert)
    assert result.exit_code == code, result.stderr
    if code:
        assert "error 46 at " + str(depth) + " depth lookup: RFC 3779 resource not subset of parent's resources" in result.stderr
    else:
        assert result.stdout == str(leaf_cert[0]) + ": OK\n"
