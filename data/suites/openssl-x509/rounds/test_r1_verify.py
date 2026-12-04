import pytest

from test_r1_x509 import cert, ok


CA_EXT = "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n"
AKID = "authorityKeyIdentifier=keyid:always\n"
LEAF_EXT = "basicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature\n" + AKID
NOW = "1893456000"  # 2030-01-01, independent of the machine clock


def chain(run_cli, directory, root_extra="", middle_extra="", leaf_extra="", leaf_subject=None):
    root = cert(run_cli, directory, "root", CA_EXT + root_extra, seed=1)
    middle = cert(run_cli, directory, "middle", CA_EXT + AKID + middle_extra,
                  issuer=root, seed=2, serial=2)
    leaf = cert(run_cli, directory, "leaf", LEAF_EXT + leaf_extra,
                issuer=middle, seed=3, serial=3, subject=leaf_subject)
    return root, middle, leaf


def verify(run_cli, root, middle, leaf, *options):
    return run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
                   "-untrusted", str(middle[0]), "-attime", NOW, *options, str(leaf[0]))


@pytest.mark.parametrize("options,code,message", [
    ([], 0, ": OK"), (["-x509_strict", "-check_ss_sig", "-show_chain"], 0, "depth=2: CN=root"),
    (["-verify_depth", "0"], 2, "certificate chain too long"),
    (["-auth_level", "5"], 2, "EE certificate key too weak"),
    (["-attime", "0"], 2, "certificate is not yet valid"),
    (["-attime", "2556144000"], 2, "certificate has expired"),
    (["-verify_hostname", "www.example.test"], 0, ": OK"),
    (["-verify_hostname", "bad.test"], 2, "hostname mismatch"),
    (["-verify_email", "user@example.test"], 0, ": OK"),
    (["-verify_email", "nobody@example.test"], 2, "email address mismatch"),
    (["-verify_ip", "192.0.2.1"], 0, ": OK"),
    (["-verify_ip", "192.0.2.2"], 2, "IP address mismatch"),
    (["-purpose", "sslserver"], 0, ": OK"),
    (["-purpose", "sslclient"], 2, "unsuitable certificate purpose"),
    (["-purpose", "smimesign"], 2, "unsuitable certificate purpose"),
    (["-purpose", "smimeencrypt"], 2, "unsuitable certificate purpose"),
    (["-purpose", "timestampsign"], 2, "unsuitable certificate purpose"),
    (["-purpose", "codesign"], 2, "unsuitable certificate purpose"),
    (["-purpose", "crlsign"], 2, "unsuitable certificate purpose"),
    (["-purpose", "ocsphelper"], 0, ": OK"),
    (["-purpose", "any"], 0, ": OK"),
    (["-suiteB_128"], 2, "Suite B: invalid public key algorithm"),
    (["-crl_check"], 2, "unable to get certificate CRL"),
])
def test_chain_verification_options(run_cli, tmp_path, options, code, message):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra=
        "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:*.example.test,email:user@example.test,IP:192.0.2.1\n")
    result = verify(run_cli, root, middle, leaf, *options)
    assert result.exit_code == code, result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("constraint,san,subject,code,message", [
    ("permitted;DNS:.example.test", "DNS:www.example.test", None, 0, ": OK"),
    ("permitted;DNS:.example.test", "DNS:example.test", None, 2, "permitted subtree violation"),
    ("excluded;DNS:bad.example.test", "DNS:bad.example.test", None, 2, "excluded subtree violation"),
    ("permitted;email:example.test", "email:user@example.test", None, 0, ": OK"),
    ("permitted;email:example.test", "email:user@other.test", None, 2, "permitted subtree violation"),
    ("permitted;email:user@example.test", "email:other@example.test", None, 2, "permitted subtree violation"),
    ("permitted;URI:.example.test", "URI:https://www.example.test/path", None, 0, ": OK"),
    ("permitted;URI:.example.test", "URI:https://other.test/path", None, 2, "permitted subtree violation"),
    ("permitted;URI:.example.test", "URI:urn:example:foo", None, 2, "unsupported or invalid name syntax"),
    ("permitted;IP:192.0.2.0/255.255.255.0", "IP:192.0.2.5", None, 0, ": OK"),
    ("permitted;IP:192.0.2.0/255.255.255.0", "IP:198.51.100.1", None, 2, "permitted subtree violation"),
    ("excluded;IP:2001:db8::/ffff:ffff::", "IP:2001:db8::1", None, 2, "excluded subtree violation"),
    ("permitted;dirName:allowed\n[allowed]\nO=Example", "DNS:www.example.test", "/O=Example/CN=leaf", 0, ": OK"),
    ("permitted;dirName:allowed\n[allowed]\nO=Example", "DNS:www.example.test", "/O=Other/CN=leaf", 2, "permitted subtree violation"),
])
def test_name_constraints(run_cli, tmp_path, constraint, san, subject, code, message):
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="nameConstraints=critical," + constraint + "\n",
        leaf_extra="subjectAltName=" + san + "\n", leaf_subject=subject)
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == code, result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("middle_policy,leaf_policy,options,code", [
    ("1.2.3.4", "1.2.3.4", ["-policy", "1.2.3.4", "-explicit_policy"], 0),
    ("1.2.3.4", "1.2.3.5", ["-policy", "1.2.3.4", "-explicit_policy"], 2),
    ("2.5.29.32.0", "1.2.3.4", ["-policy", "1.2.3.4", "-explicit_policy"], 0),
    ("2.5.29.32.0", "1.2.3.4", ["-policy", "1.2.3.4", "-explicit_policy", "-inhibit_any"], 2),
    ("1.2.3.4", "2.5.29.32.0", ["-policy", "1.2.3.4", "-explicit_policy"], 0),
    ("1.2.3.4", "1.2.3.4", ["-policy", "1.2.3.5", "-policy_check"], 0),
    ("1.2.3.4", "1.2.3.4", ["-policy", "2.5.29.32.0", "-explicit_policy"], 0),
    ("1.2.3.4", "1.2.3.5", ["-policy", "1.2.3.4", "-explicit_policy"], 2),
])
def test_policy_tree(run_cli, tmp_path, middle_policy, leaf_policy, options, code):
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="certificatePolicies=" + middle_policy + "\n",
        leaf_extra="certificatePolicies=" + leaf_policy + "\n")
    result = verify(run_cli, root, middle, leaf, "-policy_print", *options)
    assert result.exit_code == code, result.stderr
    if code:
        assert "no explicit policy" in result.stderr
    else:
        assert str(leaf[0]) + ": OK\n" in result.stdout
    assert "User Policies:" in result.stderr + result.stdout


@pytest.mark.parametrize("inhibit,code", [(False, 0), (True, 2)])
def test_policy_mapping(run_cli, tmp_path, inhibit, code):
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="certificatePolicies=1.2.3.4\npolicyMappings=1.2.3.4:1.2.3.5\n",
        leaf_extra="certificatePolicies=1.2.3.5\n")
    options = ["-policy", "1.2.3.4", "-explicit_policy", "-policy_print"]
    if inhibit:
        options += ["-inhibit_map"]
    result = verify(run_cli, root, middle, leaf, *options)
    assert result.exit_code == code, result.stderr
    assert ("no explicit policy" if code else ": OK") in result.stderr + result.stdout


@pytest.mark.parametrize("lookup", ["CAfile", "CApath", "CAstore", "trusted"])
def test_trust_lookup_and_partial_chain(run_cli, tmp_path, lookup):
    root, middle, leaf = chain(run_cli, tmp_path)
    trust = root[0]
    if lookup in ("CApath", "CAstore"):
        trust = tmp_path / "trust"
        trust.mkdir()
        (trust / "root.pem").write_bytes(root[0].read_bytes())
        ok(run_cli, "rehash", trust)
    result = run_cli("verify", "-no-CAfile", "-no-CApath", "-no-CAstore", "-" + lookup,
                     str(trust), "-attime", NOW, "-untrusted", str(middle[0]), str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    result = run_cli("verify", "-no-CAfile", "-no-CApath", "-no-CAstore", "-trusted",
                     str(middle[0]), "-partial_chain", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 0
    assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("ignore,code", [(False, 2), (True, 0)])
def test_unhandled_critical_extension(run_cli, tmp_path, ignore, code):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="1.2.3.99=critical,ASN1:NULL\n")
    result = verify(run_cli, root, middle, leaf, *(["-ignore_critical"] if ignore else []))
    assert result.exit_code == code
    assert (": OK" if ignore else "unhandled critical extension") in result.stdout + result.stderr
