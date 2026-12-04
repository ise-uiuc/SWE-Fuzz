"""CA/Browser Forum key-usage requirements for the code-signing purpose."""
import pytest

from test_r1_x509 import cert
from test_r1_verify import CA_EXT, NOW


@pytest.mark.parametrize("usage,eku,success", [
    (None, "codeSigning", False),
    ("critical,keyEncipherment", "codeSigning", False),
    ("critical,digitalSignature,keyCertSign", "codeSigning", False),
    ("critical,digitalSignature,cRLSign", "codeSigning", False),
    ("digitalSignature", "codeSigning", False),
    ("critical,digitalSignature", None, False),
    ("critical,digitalSignature", "clientAuth", False),
    ("critical,digitalSignature", "codeSigning,anyExtendedKeyUsage", False),
    ("critical,digitalSignature", "codeSigning,serverAuth", False),
    ("critical,digitalSignature", "codeSigning", True),
    ("critical,digitalSignature", "codeSigning,clientAuth,emailProtection", True),
])
def test_code_signing_purpose_key_usage_requirements(run_cli, tmp_path, usage, eku, success):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    extensions = "basicConstraints=CA:FALSE\n"
    if usage is not None:
        extensions += "keyUsage=" + usage + "\n"
    if eku is not None:
        extensions += "extendedKeyUsage=" + eku + "\n"
    leaf = cert(run_cli, tmp_path, "signer", extensions, issuer=root, seed=2)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-purpose", "codesign", str(leaf[0]))
    assert result.exit_code == (0 if success else 2), result.stderr
    if success:
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        assert result.stdout == ""
        assert "error 26 at 0 depth lookup: unsuitable certificate purpose\n" in result.stderr
