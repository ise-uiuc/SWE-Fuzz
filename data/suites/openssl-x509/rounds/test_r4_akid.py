"""Authority identifiers with absent/empty issuer SKIDs and nonss qualifiers."""
import pytest

from test_r1_x509 import cert, ok, key_file
from test_r1_verify import CA_EXT


@pytest.mark.parametrize("qualifiers,selfsigned,skid,expected", [
    ("keyid:nonss,issuer:nonss", True, "subjectKeyIdentifier=01:02", None),
    ("keyid:nonss,issuer:nonss", False, "subjectKeyIdentifier=01:02", "01:02"),
    ("issuer:nonss", True, "", None),
    ("issuer:nonss", False, "", "DirName:/CN=root"),
    ("keyid,issuer", False, "", "DirName:/CN=root"),
    ("keyid,issuer", False, "subjectKeyIdentifier=DER:0400", "DirName:/CN=root"),
    ("keyid,issuer:always", False, "subjectKeyIdentifier=01:02", "serial:1"),
    ("keyid:nonss,issuer:always", True, "subjectKeyIdentifier=01:02", "DirName:/CN=leaf"),
])
def test_authority_identifier_qualifiers(run_cli, tmp_path, qualifiers, selfsigned, skid, expected):
    issuer = None
    if not selfsigned:
        issuer = cert(run_cli, tmp_path, "root", "basicConstraints=CA:TRUE\n" + skid)
    path, _ = cert(run_cli, tmp_path, "leaf", skid + "\nauthorityKeyIdentifier=" + qualifiers,
                   issuer=issuer, seed=2)
    text = ok(run_cli, "x509", "-in", path, "-noout", "-text").stdout
    if expected is None:
        assert "X509v3 Authority Key Identifier" not in text
    else:
        assert "X509v3 Authority Key Identifier" in text
        assert expected in text


@pytest.mark.parametrize("skid", ["", "subjectKeyIdentifier=DER:0400"])
def test_required_issuer_keyid_missing(run_cli, tmp_path, skid):
    root = cert(run_cli, tmp_path, "root", "basicConstraints=CA:TRUE\n" + skid)
    config = tmp_path / "leaf.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n[ext]\nauthorityKeyIdentifier=keyid:always\n")
    result = run_cli("req", "-new", "-x509", "-key", str(key_file(tmp_path, seed=2)),
                     "-CA", str(root[0]), "-CAkey", str(root[1]), "-subj", "/CN=leaf",
                     "-config", str(config), "-extensions", "ext")
    assert result.exit_code == 1
    assert "unable to get issuer keyid" in result.stderr
