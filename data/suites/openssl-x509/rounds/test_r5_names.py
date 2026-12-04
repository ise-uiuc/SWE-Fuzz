"""Exact separators, omitted labels, and label alignment in name output."""
import pytest

from test_r1_der_extensions import seq, aset, tlv, CN, OID, utf
from test_r1_x509 import ok
from test_r3_printing import csr


@pytest.mark.parametrize("options,expected", [
    ("sep_semi_plus_space,sname", "OU=Team + CN=Alice; O=Example; 1.2.3.4=Value"),
    ("sep_semi_plus_space,nofname", "Team + Alice; Example; Value"),
    ("sep_comma_plus,nofname,dn_rev", "Value,Example,Alice+Team"),
    ("sep_comma_plus_space,lname,space_eq", "organizationalUnitName = Team + commonName = Alice, organizationName = Example, 1.2.3.4 = Value"),
    ("sep_comma_plus_space,sname,align", "OU        =Team + CN        =Alice, O         =Example, 1.2.3.4=Value"),
    ("sep_comma_plus_space,lname,align", "organizationalUnitName   =Team + commonName               =Alice, organizationName         =Example, 1.2.3.4=Value"),
])
def test_name_separators_and_field_names(run_cli, tmp_path, options, expected):
    # DER SET ordering puts the shorter OU encoding before CN.
    name = seq(aset(seq(CN, utf("Alice")), seq(tlv(6, bytes.fromhex("55040b")), utf("Team"))),
               aset(seq(tlv(6, bytes.fromhex("55040a")), utf("Example"))),
               aset(seq(OID, utf("Value"))))
    path = csr(run_cli, tmp_path, name=name)
    result = ok(run_cli, "req", "-inform", "DER", "-in", path,
                "-subject", "-noout", "-nameopt", options)
    assert result.stdout == "subject=" + expected + "\n"
