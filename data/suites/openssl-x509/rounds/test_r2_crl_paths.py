"""CRL chain checks, lookup, distribution points, and signed malformed times."""
import base64

import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, AKID, NOW, chain, verify
from test_r1_crl import make_crl
from test_r1_der_extensions import seq, tlv
from test_r2_verify import children, pem_der


@pytest.mark.parametrize("mode,message", [
    ("full", ": OK"), ("missing", "unable to get certificate CRL"),
    ("partial", ": OK"), ("directory", ": OK"), ("bad_signature", "CRL signature failure"),
    ("no_crlsign", "key usage does not include CRL signing"),
    ("critical", "unhandled critical CRL extension"),
    ("ignore_critical", ": OK"), ("remove", ": OK"),
])
def test_crl_chain_and_lookup(run_cli, tmp_path, mode, message):
    if mode == "no_crlsign":
        root = cert(run_cli, tmp_path, "root", CA_EXT)
        middle = cert(run_cli, tmp_path, "middle", "basicConstraints=critical,CA:TRUE\nkeyUsage=keyCertSign\nsubjectKeyIdentifier=hash\n" + AKID, issuer=root, seed=2)
        leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=middle, seed=3, serial=3)
    else:
        root, middle, leaf = chain(run_cli, tmp_path)
    extra = "1.2.3.99=critical,ASN1:NULL\n" if mode in ("critical", "ignore_critical") else ""
    middle_crl = make_crl(run_cli, tmp_path, middle, "middle-crl", extra=extra,
                          revoked=mode == "remove", reason="removeFromCRL")
    root_crl = make_crl(run_cli, tmp_path, root, "root-crl")
    if mode == "bad_signature":
        bad = tmp_path / "bad.pem"
        ok(run_cli, "crl", "-in", middle_crl, "-badsig", "-out", bad)
        middle_crl = bad
    crls = tmp_path / "bundle.pem"
    crls.write_bytes(middle_crl.read_bytes() + (b"" if mode == "missing" else root_crl.read_bytes()))
    options = ["-crl_check_all", "-CRLfile", str(crls)]
    if mode == "ignore_critical":
        options += ["-ignore_critical"]
    if mode == "partial":
        result = run_cli("verify", "-trusted", str(middle[0]), "-partial_chain", "-attime", NOW,
                         "-CRLfile", str(middle_crl), "-crl_check_all", str(leaf[0]))
    elif mode == "directory":
        store = tmp_path / "store"
        store.mkdir()
        (store / "root.pem").write_bytes(root[0].read_bytes())
        (store / "crls.pem").write_bytes(middle_crl.read_bytes())
        (store / "root-crl.pem").write_bytes(root_crl.read_bytes())
        ok(run_cli, "rehash", store)
        result = run_cli("verify", "-no-CAfile", "-no-CAstore", "-CApath", str(store), "-untrusted", str(middle[0]),
                         "-attime", NOW, "-crl_check_all", str(leaf[0]))
    else:
        result = verify(run_cli, root, middle, leaf, *options)
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("mode,message", [("last", "format error in CRL's lastUpdate field"),
                                         ("next", "format error in CRL's nextUpdate field"),
                                         ("absent", ": OK")])
def test_signed_crl_time_fields(run_cli, tmp_path, mode, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    original = make_crl(run_cli, tmp_path, root)
    fields = children(pem_der(original))
    info = children(fields[0])
    # Version, signature, issuer, thisUpdate, nextUpdate, extensions.
    if mode == "absent":
        del info[4]
    else:
        info[3 if mode == "last" else 4] = tlv(23, b"300230000000Z")
    fields[0] = seq(*info)
    data, signature = tmp_path / "info.der", tmp_path / "signature"
    data.write_bytes(fields[0])
    ok(run_cli, "pkeyutl", "-sign", "-rawin", "-inkey", root[1], "-in", data, "-out", signature)
    fields[2] = tlv(3, b"\x00" + signature.read_bytes())
    path = tmp_path / "changed.pem"
    path.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(seq(*fields)).decode() + "\n-----END X509 CRL-----\n")
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                     "-CRLfile", str(path), "-crl_check", str(leaf[0]))
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr
    if mode == "absent":
        assert "Next Update: NONE" in ok(run_cli, "crl", "-in", path, "-text", "-noout").stdout


@pytest.mark.parametrize("matching,message", [(True, ": OK"), (False, "different CRL scope")])
def test_distribution_point_name_scope(run_cli, tmp_path, matching, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "crlDistributionPoints=URI:http://crl.example.test/list\n",
                issuer=root, seed=3, serial=3)
    extra = "issuingDistributionPoint=critical,@idp\n[idp]\nfullname=URI:http://" + ("crl.example.test/list" if matching else "other.test/list") + "\nonlyuser=TRUE\n"
    crl = make_crl(run_cli, tmp_path, root, extra=extra)
    result = run_cli("verify", "-CAfile", str(root[0]), "-CRLfile", str(crl), "-attime", NOW,
                     "-crl_check", str(leaf[0]))
    assert result.exit_code == (0 if matching else 2), result.stderr
    assert message in result.stdout + result.stderr


def test_idp_inconsistent_scope(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, root, extra="issuingDistributionPoint=critical,onlyuser:TRUE,onlyCA:TRUE\n")
    result = run_cli("verify", "-CAfile", str(root[0]), "-CRLfile", str(crl), "-attime", NOW,
                     "-crl_check", str(leaf[0]))
    assert result.exit_code == 2
    assert "unable to get certificate CRL" in result.stderr
