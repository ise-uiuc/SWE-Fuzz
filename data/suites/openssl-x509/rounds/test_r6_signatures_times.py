"""Signature security metadata and strict certificate time syntax via the CLI."""
import pytest

from test_r1_x509 import ok, key_file, cert
from test_r1_containers import RSA_KEY
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_der_extensions import seq, tlv, OID
from test_r2_verify import children, pem_der, write_pem


def issue(run_cli, directory, key, name, digest=None, issuer=None, deterministic=False):
    config = directory / (name + ".cnf")
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n[ext]\n" + CA_EXT)
    output = directory / (name + ".pem")
    args = ["req", "-new", "-x509", "-key", key, "-subj", "/CN=" + name,
            "-config", config, "-extensions", "ext", "-out", output,
            "-set_serial", "1", "-not_before", "20200101000000Z", "-not_after", "20490101000000Z"]
    if digest:
        args.append("-" + digest)
    if issuer:
        args += ["-CA", issuer, "-CAkey", key]
    if deterministic:
        args += ["-sigopt", "deterministic:1"]
    ok(run_cli, *args)
    return output


@pytest.mark.parametrize("digest,algorithm,weak", [
    ("sha1", "sha1WithRSAEncryption", True),
    ("md5", "md5WithRSAEncryption", True),
    ("sha256", "sha256WithRSAEncryption", False),
    ("sha384", "sha384WithRSAEncryption", False),
    ("sha224", "sha224WithRSAEncryption", False),
    ("sha3-256", "RSA-SHA3-256", False),
])
def test_rsa_signature_security_level(run_cli, tmp_path, digest, algorithm, weak):
    key = tmp_path / "rsa.pem"
    key.write_text(RSA_KEY)
    root = issue(run_cli, tmp_path, key, "root", "sha256")
    leaf = issue(run_cli, tmp_path, key, "leaf", digest, root)
    text = ok(run_cli, "x509", "-in", leaf, "-text", "-noout").stdout
    assert "Signature Algorithm: " + algorithm in text
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root),
                     "-attime", NOW, "-auth_level", "1", str(leaf))
    assert result.exit_code == (2 if weak else 0), result.stderr
    if weak:
        assert "error 68 at 0 depth lookup: CA signature digest algorithm too weak" in result.stderr
    else:
        assert result.stdout == str(leaf) + ": OK\n"
    low = ok(run_cli, "verify", "-no-CApath", "-no-CAstore", "-CAfile", root,
             "-attime", NOW, "-auth_level", "0", leaf)
    assert low.stdout == str(leaf) + ": OK\n"


@pytest.mark.parametrize("algorithm", ["ML-DSA-44", "ML-DSA-65", "ML-DSA-87"])
def test_mldsa_certificate_request_and_security_metadata(run_cli, tmp_path, algorithm):
    key = tmp_path / "mldsa.pem"
    ok(run_cli, "genpkey", "-algorithm", algorithm, "-pkeyopt", "hexseed:" + "01" * 32, "-out", key)
    root = issue(run_cli, tmp_path, key, "root", deterministic=True)
    leaf = issue(run_cli, tmp_path, key, "leaf", issuer=root, deterministic=True)
    result = ok(run_cli, "verify", "-no-CApath", "-no-CAstore", "-CAfile", root,
                "-attime", NOW, "-auth_level", "3", leaf)
    assert result.stdout == str(leaf) + ": OK\n"
    request = tmp_path / "request.pem"
    ok(run_cli, "x509", "-in", leaf, "-x509toreq", "-signkey", key,
       "-sigopt", "deterministic:1", "-out", request)
    result = ok(run_cli, "req", "-in", request, "-verify", "-text", "-noout")
    assert "Certificate request self-signature verify OK" in result.stdout
    assert "Signature Algorithm: " + algorithm in result.stdout


@pytest.mark.parametrize("algorithm,message", [
    (seq(OID), "CA signature digest algorithm too weak"),
    (seq(bytes.fromhex("06062a8503020203")), "certificate signature failure"),
    (seq(bytes.fromhex("06092a864886f70d01010a"), tlv(5)), "certificate signature failure"),
])
def test_unusable_signature_security_metadata(run_cli, tmp_path, algorithm, message):
    root, _ = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf, _ = cert(run_cli, tmp_path, "leaf", issuer=(root, key_file(tmp_path, "root-key")))
    fields = children(pem_der(leaf))
    tbs = children(fields[0])
    tbs[2] = algorithm
    fields[0], fields[1] = seq(*tbs), algorithm
    write_pem(leaf, seq(*fields))
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root),
                     "-attime", NOW, "-auth_level", "1", str(leaf))
    assert result.exit_code == 2
    assert message in result.stderr


@pytest.mark.parametrize("inner,outer,matching", [
    (tlv(1, b"\xff"), tlv(1, b"\x00"), False),
    (OID, bytes.fromhex("06032a0305"), False),
    (tlv(4, b"a"), tlv(4, b"b"), False),
    (tlv(4, b"a"), tlv(5), False),
    (b"", tlv(5), False),
    (tlv(5), b"", False),
    (tlv(5), tlv(5), True),
    (OID, OID, True),
    (tlv(1, b"\xff"), tlv(1, b"\xff"), True),
    (tlv(4, b"a"), tlv(4, b"a"), True),
])
def test_strict_signature_parameter_comparison(run_cli, tmp_path, inner, outer, matching):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf, _ = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    fields = children(pem_der(leaf))
    tbs = children(fields[0])
    ed25519 = bytes.fromhex("06032b6570")
    tbs[2] = seq(ed25519, inner)
    fields[0], fields[1] = seq(*tbs), seq(ed25519, outer)
    write_pem(leaf, seq(*fields))
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
                     "-attime", NOW, "-x509_strict", str(leaf))
    assert result.exit_code == 2
    # Matching parameters pass the consistency check but the edited TBS no
    # longer has its original signature. Different parameters fail earlier.
    expected = ("error 7 at 0 depth lookup: certificate signature failure" if matching
                else "error 78 at 0 depth lookup: cert info signature and signature algorithm mismatch")
    assert expected in result.stderr
    if matching:
        assert "signature algorithm mismatch" not in result.stderr


@pytest.mark.parametrize("before,after,expected", [
    ("200101000000Z", "490101000000Z", "notBefore=2020-01-01 00:00:00Z\nnotAfter=2049-01-01 00:00:00Z\n"),
    ("19500101000000Z", "20500101000000Z", "notBefore=1950-01-01 00:00:00Z\nnotAfter=2050-01-01 00:00:00Z\n"),
    ("00000101000000Z", "99991231235959Z", "notBefore=   0-01-01 00:00:00Z\nnotAfter=9999-12-31 23:59:59Z\n"),
])
def test_x509_time_type_boundaries(run_cli, tmp_path, before, after, expected):
    path, _ = cert(run_cli, tmp_path, "time", before=before, after=after)
    result = ok(run_cli, "x509", "-in", path, "-dates", "-noout", "-dateopt", "iso_8601")
    assert result.stdout == expected
    dates = children(children(pem_der(path))[0])[4]
    before_der, after_der = children(dates)
    assert before_der[0] == (23 if before.startswith(("20", "1950")) else 24)
    assert after_der[0] == (23 if after.startswith("49") else 24)


@pytest.mark.parametrize("value", [
    "202001010000Z", "200101000000X", "20200101000000X", "20200230000000Z",
    "20201301000000Z", "20200101240000Z", "20200101006000Z", "20200101000060Z",
])
def test_x509_time_syntax_errors(run_cli, tmp_path, value):
    config = tmp_path / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    result = run_cli("req", "-new", "-x509", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subj", "/CN=time", "-not_before", value,
                     "-not_after", "20490101000000Z")
    assert result.exit_code == 1
    assert result.stderr == 'start date is invalid, it should be "today" or have format [CC]YYMMDDHHMMSSZ\n'
