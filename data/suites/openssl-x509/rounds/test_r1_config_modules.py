import pytest

from test_r1_x509 import cert, key_file, ok
from test_r1_verify import chain, verify


def config_file(tmp_path, oid="Long Custom Name, 1.2.3.999", table="min:2,max:12,mask:UTF8,flags:nomask"):
    path = tmp_path / "openssl.cnf"
    path.write_text("openssl_conf=init\n[init]\noid_section=oids\nstbl_section=strings\n"
                    "[oids]\ncustomName=" + oid + "\n[strings]\nCN=" + table + "\n"
                    "customName=min:1,max:20,mask:PRINTABLESTRING,flags:nomask\n"
                    "[req]\ndistinguished_name=dn\n[dn]\n")
    return path


@pytest.mark.parametrize("oid", ["1.2.3.999", ",1.2.3.999", "  Long Custom Name  ,  1.2.3.999"])
def test_oid_and_string_table_modules(run_cli, tmp_path, oid):
    config = config_file(tmp_path, oid=oid)
    key = key_file(tmp_path)
    csr = tmp_path / "request.pem"
    result = run_cli("req", "-new", "-key", str(key), "-subj", "/CN=Example/customName=value",
                     "-config", str(config), "-out", str(csr))
    assert result.exit_code == 0, result.stderr
    result = ok(run_cli, "asn1parse", "-in", csr)
    assert "OBJECT            :1.2.3.999" in result.stdout
    assert "PRINTABLESTRING   :value" in result.stdout
    assert "Example" in result.stdout


@pytest.mark.parametrize("table", ["min:abc", "max:abc", "mask:UNKNOWN", "flags:UNKNOWN", "unknown:1", "min"])
def test_invalid_string_table_configuration(run_cli, tmp_path, table):
    config = config_file(tmp_path, table=table)
    key = key_file(tmp_path)
    result = run_cli("req", "-new", "-key", str(key), "-subj", "/CN=Example", "-config", str(config))
    assert result.exit_code == 1
    assert "invalid string table value" in result.stderr


@pytest.mark.parametrize("subject,message", [("A", "string too short"), ("A" * 13, "string too long")])
def test_string_table_subject_length_limits(run_cli, tmp_path, subject, message):
    config = config_file(tmp_path)
    key = key_file(tmp_path)
    result = run_cli("req", "-new", "-key", str(key), "-subj", "/CN=" + subject, "-config", str(config))
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize("common_name,code", [("www.example.test", 0), ("bad.other.test", 2),
                                               ("singlelabel", 0), ("a-b.example.test", 0)])
def test_common_name_constraints_without_san(run_cli, tmp_path, common_name, code):
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra="nameConstraints=permitted;DNS:.example.test\n",
                               leaf_subject="/CN=" + common_name)
    result = verify(run_cli, root, middle, leaf, "-verify_hostname", common_name)
    assert result.exit_code == 2, result.stderr
    assert "hostname mismatch" in result.stderr


def test_attribute_authority_distribution_point(run_cli, tmp_path):
    extensions = ("aAissuingDistributionPoint=point\n[point]\nfullname=URI:http://crl.example.test\n"
                  "reasons=keyCompromise,AACompromise\nindirectCRL=TRUE\ncontainsUserAttributeCerts=TRUE\n"
                  "containsAACerts=TRUE\ncontainsSOAPublicKeyCerts=TRUE\n")
    path, _ = cert(run_cli, tmp_path, "sample", extensions)
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert "Indirect CRL: TRUE" in result.stdout
    assert "Contains Attribute Authority (AA) Certificates: TRUE" in result.stdout
    assert "Contains Source Of Authority (SOA) Public Key Certificates: TRUE" in result.stdout
