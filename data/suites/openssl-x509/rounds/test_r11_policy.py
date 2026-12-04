"""anyPolicy at the final policy-tree level, critical policies and empty trees."""
import pytest

from test_r1_verify import chain, verify


@pytest.mark.parametrize("critical", [False, True])
@pytest.mark.parametrize("policies", [[], ["1.2.3.4"], ["1.2.3.4", "1.2.3.5"], ["2.5.29.32.0"]])
def test_any_policy_leaf_supplies_user_policy_nodes(run_cli, tmp_path, critical, policies):
    extension = "certificatePolicies=" + ("critical," if critical else "") + "2.5.29.32.0\n"
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=extension, leaf_extra=extension)
    options = [arg for policy in policies for arg in ("-policy", policy)]
    result = verify(run_cli, root, middle, leaf, "-policy_check", "-policy_print", *options)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    assert "Authority Policies:\n  Policy: X509v3 Any Policy\n" in result.stderr
    for policy in policies:
        name = "X509v3 Any Policy" if policy == "2.5.29.32.0" else policy
        assert "Policy: " + name + "\n" in result.stderr
    assert "Critical\n" in result.stderr if critical else "Non Critical\n" in result.stderr


@pytest.mark.parametrize("middle_policies,leaf_policies", [
    ("", ""),
    ("certificatePolicies=1.2.3.4\n", ""),
    ("certificatePolicies=1.2.3.4\n", "certificatePolicies=1.2.3.5\n"),
])
def test_policy_check_accepts_empty_tree_without_explicit_requirement(run_cli, tmp_path, middle_policies, leaf_policies):
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=middle_policies, leaf_extra=leaf_policies)
    result = verify(run_cli, root, middle, leaf, "-policy_check", "-policy_print", "-policy", "1.2.3.4")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    assert "Authority Policies: <empty>\nUser Policies: <empty>\n" in result.stderr


@pytest.mark.parametrize("policy", ["1.2.3.5", "1.2.3.6"])
def test_explicit_policy_rejects_nonempty_tree_without_user_match(run_cli, tmp_path, policy):
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="certificatePolicies=1.2.3.4\n",
        leaf_extra="certificatePolicies=1.2.3.4\n")
    result = verify(run_cli, root, middle, leaf, "-explicit_policy", "-policy", policy, "-policy_print")
    assert result.exit_code == 2
    assert "error 43 at 0 depth lookup: no explicit policy\n" in result.stderr
    assert "Authority Policies: <empty>\nUser Policies: <empty>\n" in result.stderr


@pytest.mark.parametrize("encoding", ["0500", "30020500"])
def test_certificate_policy_decode_error_is_rejected(run_cli, tmp_path, encoding):
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="certificatePolicies=DER:" + encoding + "\n",
        leaf_extra="certificatePolicies=1.2.3.4\n")
    result = verify(run_cli, root, middle, leaf, "-policy_check")
    assert result.exit_code == 2
    assert "invalid or inconsistent certificate policy extension" in result.stderr


@pytest.mark.parametrize("requested", ["1.2.3.4", "1.2.3.5", "1.2.3.6"])
def test_any_and_specific_policy_authority_nodes(run_cli, tmp_path, requested):
    policies = "certificatePolicies=2.5.29.32.0,1.2.3.4,1.2.3.5\n"
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=policies, leaf_extra=policies)
    result = verify(run_cli, root, middle, leaf, "-explicit_policy", "-policy_print", "-policy", requested)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    assert "Authority Policies:\n  Policy: X509v3 Any Policy\n" in result.stderr
    assert "User Policies:\n  Policy: " + requested + "\n" in result.stderr
