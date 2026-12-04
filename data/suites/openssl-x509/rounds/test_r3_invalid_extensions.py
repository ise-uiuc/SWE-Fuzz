"""Valid extension envelopes containing unusable ASN.1 values."""
import pytest

from test_r1_verify import chain, verify
from test_r1_der_extensions import seq, tlv, exp
from test_r2_verify import children, change_cert


@pytest.mark.parametrize("extension", [
    "basicConstraints=CA:TRUE,pathlen:-1", "basicConstraints=CA:TRUE,pathlen:256",
    "basicConstraints=CA:TRUE,pathlen:9223372036854775808",
    "basicConstraints=DER:0500", "keyUsage=DER:030100", "keyUsage=DER:03020000",
    "keyUsage=DER:0500", "extendedKeyUsage=DER:0500", "nsCertType=DER:0500",
    "subjectKeyIdentifier=DER:0500", "authorityKeyIdentifier=DER:0500",
    "subjectAltName=DER:0500", "nameConstraints=DER:0500",
    "sbgp-ipAddrBlock=DER:0500", "sbgp-autonomousSysNum=DER:0500",
    "crlDistributionPoints=DER:0500", "proxyCertInfo=DER:0500",
])
def test_invalid_extension_cache(run_cli, tmp_path, extension):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra=extension + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == 2
    assert "ossl_x509v3_cache_extensions:invalid certificate" in result.stderr


@pytest.mark.parametrize("value,message", [
    (bytes.fromhex("3000"), "Empty Authority Key Identifier"),
    (bytes.fromhex("3003820102"), "Authority Key Identifier issuer and serial number must be paired"),
])
def test_strict_akid_fields(run_cli, tmp_path, value, message):
    root, middle, leaf = chain(run_cli, tmp_path)
    def mutate(tbs):
        extensions = children(children(tbs[-1])[0])
        for index, extension in enumerate(extensions):
            fields = children(extension)
            if fields[0] == bytes.fromhex("0603551d23"):
                fields[-1] = tlv(4, value)
                extensions[index] = seq(*fields)
        tbs[-1] = exp(3, seq(*extensions))
    leaf = change_cert(run_cli, tmp_path, leaf, middle, mutate)
    result = verify(run_cli, root, middle, leaf, "-x509_strict")
    assert result.exit_code == 2
    assert message in result.stderr
