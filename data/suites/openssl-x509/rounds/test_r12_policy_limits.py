"""Policy-tree growth limits through certificate-chain verification."""
import pytest

from test_r1_verify import chain, verify


@pytest.mark.parametrize("kind,count,success", [
    ("specific", 499, True), ("specific", 500, False),
    ("unmatched", 499, True), ("unmatched", 500, False),
    ("user", 997, True), ("user", 998, False),
])
def test_policy_tree_node_budget(run_cli, tmp_path, kind, count, success):
    # The tree counts the trust-anchor node, all certificate policy nodes,
    # and synthesized user-policy nodes against a maximum of 1000.
    policies = [f"1.2.3.{i}" for i in range(1, count + 1)]
    specific = "certificatePolicies=" + ",".join(policies) + "\n"
    any_policy = "certificatePolicies=2.5.29.32.0\n"
    middle_ext = any_policy if kind == "user" else specific
    leaf_ext = specific if kind == "specific" else any_policy
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=middle_ext, leaf_extra=leaf_ext)
    requested = policies if kind == "user" else [policies[0]]
    options = [arg for oid in requested for arg in ("-policy", oid)]
    result = verify(run_cli, root, middle, leaf, "-explicit_policy", *options)
    assert result.exit_code == (0 if success else 2), result.stderr
    if success:
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        assert result.stdout == ""
        assert "check_policy:X509 lib:" in result.stderr
        assert "error " + str(leaf[0]) + ": verification failed\n" in result.stderr

