"""s_client can report resource errors and continue certificate verification."""
import pytest

from test_r1_verify import chain, NOW
from test_r4_tls_verify import tls_server


@pytest.mark.parametrize("kind,root_resources,middle_resources,leaf_resources,code,message", [
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "RDI:1-100", "AS:10,RDI:10", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:1-100", "AS:10,RDI:10", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-autonomousSysNum", "AS:1-100,RDI:1-100", "AS:1-100,RDI:1-100", "AS:200,RDI:200", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-autonomousSysNum", "AS:inherit,RDI:inherit", "AS:inherit,RDI:inherit", "AS:10,RDI:10", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-ipAddrBlock", "IPv4:0.0.0.0/0", "IPv6:2001:db8::/32", "IPv4:192.0.2.1/32", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-ipAddrBlock", "IPv4:192.0.2.0/24", "IPv4:192.0.2.0/25", "IPv4:192.0.2.200/32", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-ipAddrBlock", "IPv4:inherit", "IPv4:inherit", "IPv4:inherit", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-autonomousSysNum", "AS:1-100", "", "AS:10", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-ipAddrBlock", "IPv4:0.0.0.0/0", "", "IPv4:192.0.2.1/32", 46, "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-autonomousSysNum", "AS:1-100", "DER:300aa008300602010a020101", "AS:10", 41, "invalid or inconsistent certificate extension"),
])
def test_tls_reports_resource_errors_while_continuing(run_cli, tmp_path, kind, root_resources,
                                                     middle_resources, leaf_resources, code, message):
    def extension(value):
        return kind + "=" + value + "\n" if value else ""
    root, middle, leaf = chain(run_cli, tmp_path, root_extra=extension(root_resources),
                              middle_extra=extension(middle_resources), leaf_extra=extension(leaf_resources))
    server_chain = tmp_path / "chain.pem"
    server_chain.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    with tls_server(run_cli, tmp_path, leaf, (server_chain, root[1])) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                         "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5", "-ign_eof",
                         stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert f"verify error:num={code}:{message}" in result.stderr
    assert f"Verify return code: {code} ({message})" in result.stdout
    assert "HTTP/1.0 200 ok" in result.stdout
