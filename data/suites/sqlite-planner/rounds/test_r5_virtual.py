"""Loadable modules exercised exclusively through sqlite3 SQL statements."""
from pathlib import Path
import subprocess

import pytest

from test_r2_vtab import SOURCE


@pytest.fixture(scope="module")
def rhs_probe(tmp_path_factory):
    directory = tmp_path_factory.mktemp("r5_rhs")
    repo = Path(__file__).resolve().parents[4]
    # The API specifies SQLITE_MISUSE and a NULL value for invalid indices.
    # Check those contracts inside xBestIndex, where this API is valid.
    checks = """
  sqlite3_value *value=(sqlite3_value*)1;
  if(sqlite3_vtab_rhs_value(p,-1,&value)!=SQLITE_MISUSE || value!=0)
    return SQLITE_ERROR;
  value=(sqlite3_value*)1;
  if(sqlite3_vtab_rhs_value(p,p->nConstraint,&value)!=SQLITE_MISUSE || value!=0)
    return SQLITE_ERROR;
  for(int j=0;j<p->nConstraint;j++){
    sqlite3_value *first=0,*second=0;
    int rc=sqlite3_vtab_rhs_value(p,j,&first);
    int rc2=sqlite3_vtab_rhs_value(p,j,&second);
    if(rc!=rc2 || first!=second)return SQLITE_ERROR;
  }
"""
    source = SOURCE.replace("int mode=((Table*)tab)->mode, n=0;",
                            "int mode=((Table*)tab)->mode, n=0;"+checks)
    path = directory / "rhsprobe.c"
    path.write_text("#include <stdio.h>\n"+source)
    library = directory / "rhsprobe.so"
    built = subprocess.run(["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo/"src"),
                            str(path), "-o", str(library)], capture_output=True, text=True, timeout=30)
    assert built.returncode == 0, built.stderr
    return library


@pytest.mark.parametrize("mode", [0,1,2,3,4,5,6,7])
@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM v WHERE a=2", "2\n"),
    ("SELECT a FROM v WHERE a=abs(-2)", "2\n"),
    ("SELECT a FROM v WHERE a=(SELECT 2)", "2\n"),
    ("SELECT a FROM v WHERE a IN (1,3,5) ORDER BY a", "1\n3\n5\n"),
    ("SELECT a FROM v WHERE a IS NULL", ""),
    ("SELECT a FROM v WHERE 10>b ORDER BY a", ""),
    ("SELECT a FROM v WHERE (a,b)>(2,20) AND (a,b)<(4,40) ORDER BY a", "3\n"),
    ("SELECT a FROM v WHERE (a,b)>=(2,20) AND (a,b)<=(4,40) ORDER BY a", "2\n3\n4\n"),
    ("SELECT a FROM v WHERE a IN (SELECT value FROM generate_series(2,3)) ORDER BY a", "2\n3\n"),
    ("SELECT a FROM v() WHERE a=2", "2\n"),
    ("SELECT a FROM v WHERE (a,b)=(2,20) AND probe_equal(a,2) LIMIT 1", "2\n"),
    ("SELECT a FROM v WHERE c LIKE 'X%' LIMIT 1", "1\n"),
    ("SELECT a FROM v WHERE c GLOB 'X*' LIMIT 1", "1\n"),
])
def test_virtual_rhs_contracts_and_vector_range_rechecks(run_cli, rhs_probe, mode, query, expected):
    result = run_cli("-batch", ":memory:", stdin=
                     f".load {rhs_probe} sqlite3_branchprobe_init\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\n{query};")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("mode", [0,1,2,3])
@pytest.mark.parametrize("in_first", [False, True])
def test_virtual_in_constraint_beyond_32_bit_handle_mask(run_cli, rhs_probe, mode, in_first):
    terms = [f"a>={-i}" for i in range(34)]
    terms.insert(0 if in_first else len(terms), "a IN (2,3)")
    result = run_cli("-batch", ":memory:", stdin=
                     f".load {rhs_probe} sqlite3_branchprobe_init\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\n"
                     +"SELECT a FROM v WHERE "+" AND ".join(terms)+" ORDER BY a;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n3\n")


def test_in_scan_using_unique_descending_rhs_index(run_cli, rhs_probe):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {rhs_probe} sqlite3_branchprobe_init
CREATE VIRTUAL TABLE v USING branchprobe(0);
CREATE TABLE rhs(x INTEGER); INSERT INTO rhs VALUES(2),(4);
CREATE UNIQUE INDEX rhs_desc ON rhs(x DESC);
SELECT a FROM v WHERE a IN (SELECT x FROM rhs) ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n4\n")


@pytest.mark.parametrize("mode", [0,2])
def test_vector_range_constraint_after_omit_mask_boundary(run_cli, rhs_probe, mode):
    terms = [f"a>={-i}" for i in range(20)]+["(a,b)>(2,20)", "(a,b)<(4,40)"]
    result = run_cli("-batch", ":memory:", stdin=
                     f".load {rhs_probe} sqlite3_branchprobe_init\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\n"
                     +"SELECT a FROM v WHERE "+" AND ".join(terms)+" ORDER BY a;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "3\n")
