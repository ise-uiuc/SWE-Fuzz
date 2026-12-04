"""Trust, policy, and certificate consistency decisions via openssl verify."""
import base64

import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, AKID, NOW, chain, verify
from test_r1_der_extensions import seq, tlv, exp, OID
from test_r2_asn1_templates import integer


def contents(der):
    count = der[1] & 127 if der[1] & 128 else 0
    return der[2 + count:]


def children(der):
    body = contents(der)
    result = []
    while body:
        count = body[1] & 127 if body[1] & 128 else 0
        length = int.from_bytes(body[2:2+count], "big") if count else body[1]
        end = 2 + count + length
        result.append(body[:end])
        body = body[end:]
    return result


def pem_der(path):
    return base64.b64decode("".join(path.read_text().splitlines()[1:-1]))


def write_pem(path, der):
    path.write_text("-----BEGIN CERTIFICATE-----\n" + base64.b64encode(der).decode() + "\n-----END CERTIFICATE-----\n")


def change_cert(run_cli, directory, certificate, signer, mutate, outer_alg=None, sig_bits=0):
    fields = children(pem_der(certificate[0]))
    tbs = children(fields[0])
    mutate(tbs)
    fields[0] = seq(*tbs)
    data, signature = directory / "tbs.der", directory / "signature"
    data.write_bytes(fields[0])
    ok(run_cli, "pkeyutl", "-sign", "-rawin", "-inkey", signer[1], "-in", data, "-out", signature)
    fields[1] = outer_alg or fields[1]
    fields[2] = tlv(3, bytes([sig_bits]) + signature.read_bytes())
    path = directory / "changed.pem"
    write_pem(path, seq(*fields))
    return path, certificate[1]


@pytest.mark.parametrize("extension", [
    "certificatePolicies=1.2.3.4,1.2.3.4\n",
    "certificatePolicies=2.5.29.32.0,2.5.29.32.0\n",
    "policyMappings=2.5.29.32.0:1.2.3.4\n",
    "policyMappings=1.2.3.4:2.5.29.32.0\n",
    "policyMappings=DER:3000\n",
    "policyMappings=DER:0500\n",
    "policyConstraints=DER:3000\n",
    "policyConstraints=requireExplicitPolicy:-1\n",
    "policyConstraints=inhibitPolicyMapping:-1\n",
    "inhibitAnyPolicy=-1\n",
    "inhibitAnyPolicy=DER:0500\n",
])
def test_invalid_policy_cache(run_cli, tmp_path, extension):
    prefix = "" if extension.startswith("certificatePolicies") else "certificatePolicies=1.2.3.4\n"
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra=prefix + extension, leaf_extra="certificatePolicies=1.2.3.4\n")
    result = verify(run_cli, root, middle, leaf, "-policy_check")
    assert result.exit_code == 2, result.stderr
    assert "invalid or inconsistent certificate policy extension" in result.stderr


@pytest.mark.parametrize("middle_extra,leaf_extra,options,message", [
    ("policyConstraints=requireExplicitPolicy:0\n", "", [], "no explicit policy"),
    ("policyConstraints=requireExplicitPolicy:1\n", "certificatePolicies=1.2.3.4\n", [], "no explicit policy"),
    ("certificatePolicies=1.2.3.4\npolicyConstraints=requireExplicitPolicy:9223372036854775808\n", "certificatePolicies=1.2.3.4\n", [], ": OK"),
    ("certificatePolicies=2.5.29.32.0\npolicyMappings=1.2.3.4:1.2.3.5\n", "certificatePolicies=1.2.3.5\n", ["-policy", "1.2.3.4", "-explicit_policy"], ": OK"),
    ("certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.8:1.2.3.5\n", "certificatePolicies=1.2.3.4\n", ["-policy", "1.2.3.4", "-explicit_policy"], ": OK"),
    ("certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.4:1.2.3.5,1.2.3.4:1.2.3.6\n", "certificatePolicies=1.2.3.5,1.2.3.6\n", ["-policy", "1.2.3.4", "-explicit_policy"], ": OK"),
    ("certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.4:1.2.3.5\npolicyConstraints=inhibitPolicyMapping:0\n", "certificatePolicies=1.2.3.5\n", ["-policy", "1.2.3.4", "-explicit_policy"], ": OK"),
    ("certificatePolicies=1.2.3.4\ninhibitAnyPolicy=0\n", "certificatePolicies=2.5.29.32.0\n", ["-policy", "1.2.3.4", "-explicit_policy"], "no explicit policy"),
    ("certificatePolicies=1.2.3.4,1.2.3.5\n", "certificatePolicies=1.2.3.4,1.2.3.5\n", ["-policy", "1.2.3.4", "-policy", "1.2.3.5", "-explicit_policy"], ": OK"),
])
def test_policy_counters_and_multiple_nodes(run_cli, tmp_path, middle_extra, leaf_extra, options, message):
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=middle_extra, leaf_extra=leaf_extra)
    result = verify(run_cli, root, middle, leaf, "-policy_check", "-policy_print", *options)
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("trust,reject,purpose,message", [
    ("serverAuth", None, "sslserver", ": OK"),
    ("clientAuth", None, "sslserver", "certificate rejected"),
    (None, "serverAuth", "sslserver", "certificate rejected"),
    ("serverAuth", "serverAuth", "sslserver", "certificate rejected"),
    ("anyExtendedKeyUsage", None, "sslserver", ": OK"),
    (None, "anyExtendedKeyUsage", "sslserver", "certificate rejected"),
    ("emailProtection", None, "smimesign", ": OK"),
    ("codeSigning", None, "codesign", "unsuitable certificate purpose"),
    ("timeStamping", None, "timestampsign", ": OK"),
])
def test_auxiliary_trust_decisions(run_cli, tmp_path, trust, reject, purpose, message):
    eku = {"codesign": "codeSigning", "timestampsign": "critical,timeStamping"}.get(purpose)
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="extendedKeyUsage=" + eku + "\n" if eku else "")
    trusted = tmp_path / "trusted.pem"
    options = (["-addtrust", trust] if trust else []) + (["-addreject", reject] if reject else [])
    ok(run_cli, "x509", "-in", root[0], "-trustout", "-out", trusted, *options)
    result = verify(run_cli, (trusted, root[1]), middle, leaf, "-purpose", purpose)
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("mode,message", [
    ("v2", "Using cert extension requires at least X509v3"),
    ("duplicate", "Certificate includes more than one instance of a particular extension"),
    ("signature", "cert info signature and signature algorithm mismatch"),
    ("before", "format error in certificate's notBefore field"),
    ("after", "format error in certificate's notAfter field"),
    ("sigbits", "certificate signature failure"),
])
def test_signed_certificate_inconsistencies(run_cli, tmp_path, mode, message):
    root, middle, leaf = chain(run_cli, tmp_path)
    def mutate(tbs):
        if mode == "v2":
            tbs[0] = exp(0, integer(1))
        elif mode == "duplicate":
            exts = children(children(tbs[-1])[0])
            unknown = seq(OID, tlv(4, tlv(5)))
            tbs[-1] = exp(3, seq(*exts, unknown, unknown))
        elif mode in ("before", "after"):
            dates = children(tbs[4])
            dates[0 if mode == "before" else 1] = tlv(23, b"300230000000Z")
            tbs[4] = seq(*dates)
    alg = seq(bytes.fromhex("06032b6571")) if mode == "signature" else None
    leaf = change_cert(run_cli, tmp_path, leaf, middle, mutate, outer_alg=alg, sig_bits=1 if mode == "sigbits" else 0)
    result = verify(run_cli, root, middle, leaf, *(["-x509_strict"] if mode in ("v2", "signature") else []))
    assert result.exit_code == 2, result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("options,message", [
    ([], "self-signed certificate"),
    (["-untrusted"], "self-signed certificate in certificate chain"),
])
def test_missing_trust_anchor(run_cli, tmp_path, options, message):
    root, middle, leaf = chain(run_cli, tmp_path)
    args = []
    target = root[0]
    if options:
        untrusted = tmp_path / "untrusted.pem"
        untrusted.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
        args = ["-untrusted", str(untrusted)]
        target = leaf[0]
    result = run_cli("verify", "-no-CAfile", "-no-CApath", "-no-CAstore", "-attime", NOW, *args, str(target))
    assert result.exit_code == 2
    assert message in result.stderr


def test_path_length_limit(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", "basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=keyCertSign\nsubjectKeyIdentifier=hash\n")
    middle = cert(run_cli, tmp_path, "middle", CA_EXT + AKID, issuer=root, seed=2)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=middle, seed=3)
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == 2
    assert "path length constraint exceeded" in result.stderr


@pytest.mark.parametrize("location", ["trusted", "untrusted"])
def test_choose_valid_issuer_from_same_subject(run_cli, tmp_path, location):
    root, middle, leaf = chain(run_cli, tmp_path)
    expired = cert(run_cli, tmp_path, "expired", CA_EXT + AKID, issuer=root, subject="/CN=middle", seed=2, serial=42, after="20290101000000Z")
    later = cert(run_cli, tmp_path, "later", CA_EXT + AKID, issuer=root, subject="/CN=middle", seed=2, serial=43, after="20291201000000Z")
    bundle = tmp_path / "issuers.pem"
    bundle.write_bytes(expired[0].read_bytes() + later[0].read_bytes() + middle[0].read_bytes())
    if location == "trusted":
        bundle.write_bytes(bundle.read_bytes() + root[0].read_bytes())
        result = run_cli("verify", "-trusted", str(bundle), "-no-CAfile", "-no-CApath", "-no-CAstore", "-attime", NOW, str(leaf[0]))
    else:
        result = verify(run_cli, root, (bundle, middle[1]), leaf)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
