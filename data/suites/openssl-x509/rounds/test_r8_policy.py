"""Mapped policy trees with anyPolicy, shared children and self-issued CAs."""
import pytest

from test_r1_x509 import cert
from test_r1_verify import CA_EXT, AKID, LEAF_EXT, NOW, chain, verify
from test_r1_der_extensions import seq, exp, tlv


@pytest.mark.parametrize("middle,leaf,options,code", [
    ("certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.4:1.2.3.5,1.2.3.4:1.2.3.6\n",
     "certificatePolicies=1.2.3.5,2.5.29.32.0\n", [], 0),
    ("certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.4:1.2.3.5,1.2.3.4:1.2.3.6\n",
     "certificatePolicies=1.2.3.5,1.2.3.6,2.5.29.32.0\n", [], 0),
    ("certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.4:1.2.3.5,1.2.3.4:1.2.3.6\n",
     "certificatePolicies=2.5.29.32.0\n", [], 0),
    ("certificatePolicies=1.2.3.4\n", "certificatePolicies=1.2.3.4,2.5.29.32.0\n", [], 0),
    ("certificatePolicies=1.2.3.4\n", "certificatePolicies=1.2.3.5,2.5.29.32.0\n", [], 0),
    ("certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.4:1.2.3.5\n",
     "certificatePolicies=2.5.29.32.0\n", ["-inhibit_map"], 2),
    ("certificatePolicies=1.2.3.4,1.2.3.5\npolicyMappings=1.2.3.4:1.2.3.6,1.2.3.5:1.2.3.6\n",
     "certificatePolicies=1.2.3.6\n", [], 0),
])
def test_policy_any_matching_with_mappings(run_cli, tmp_path, middle, leaf, options, code):
    root, issuer, target = chain(run_cli, tmp_path, middle_extra=middle, leaf_extra=leaf)
    result = verify(run_cli, root, issuer, target, "-explicit_policy", "-policy", "1.2.3.4",
                    "-policy_print", *options)
    assert result.exit_code == code, result.stderr
    if code:
        assert "no explicit policy" in result.stderr
    else:
        assert result.stdout == str(target[0]) + ": OK\n"
        assert "Policy: 1.2.3.4" in result.stderr


@pytest.mark.parametrize("self_issued", [False, True])
@pytest.mark.parametrize("constraints,options,code", [
    ("policyConstraints=requireExplicitPolicy:1,inhibitPolicyMapping:1\ninhibitAnyPolicy=1\n", [], 0),
    ("policyConstraints=requireExplicitPolicy:0\n", [], 0),
    ("", ["-inhibit_any"], 2),
    ("", ["-inhibit_map"], 0),
])
def test_policy_counters_across_key_rollover(run_cli, tmp_path, self_issued, constraints, options, code):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    first = cert(run_cli, tmp_path, "first", CA_EXT + AKID + "certificatePolicies=1.2.3.4\n" + constraints,
                 issuer=root, seed=2, serial=2)
    second = cert(run_cli, tmp_path, "second", CA_EXT + AKID + "certificatePolicies=2.5.29.32.0\n",
                  issuer=first, seed=3, serial=3, subject="/CN=first" if self_issued else "/CN=second")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "certificatePolicies=1.2.3.4\n",
                issuer=second, seed=4, serial=4)
    bundle = tmp_path / "issuers.pem"
    bundle.write_bytes(second[0].read_bytes() + first[0].read_bytes())
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
                     "-untrusted", str(bundle), "-attime", NOW, "-policy_check", "-policy_print",
                     "-policy", "1.2.3.4", "-explicit_policy", *options, str(leaf[0]))
    # Inhibit-any exempts self-issued non-leaf certificates (RFC 5280 6.1.4).
    expected = 0 if self_issued and "-inhibit_any" in options else code
    assert result.exit_code == expected, result.stderr
    if expected:
        assert "no explicit policy" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("extension,message", [
    ("certificatePolicies=DER:3000\n", "no explicit policy"),
    ("certificatePolicies=1.2.3.4\npolicyConstraints=DER:0500\n", "invalid or inconsistent certificate policy extension"),
])
def test_policy_empty_sequence_and_wrong_constraint_tag(run_cli, tmp_path, extension, message):
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=extension,
                              leaf_extra="certificatePolicies=1.2.3.4\n")
    result = verify(run_cli, root, middle, leaf, "-policy_check", "-explicit_policy")
    assert result.exit_code == 2
    assert message in result.stderr


def test_name_constraint_comparison_budget(run_cli, tmp_path):
    # NAME_CONSTRAINTS_check refuses more than 2**20 name/subtree comparisons.
    subtrees = exp(0, b"".join(seq(tlv(0x82, b".example.test")) for _ in range(1025)))
    san = seq(*(tlv(0x82, b"a.example.test") for _ in range(1025)))
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="nameConstraints=critical,DER:" + seq(subtrees).hex() + "\n",
        leaf_extra="subjectAltName=DER:" + san.hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == 2
    assert "error 1 at 0 depth lookup: unspecified certificate verification error" in result.stderr
