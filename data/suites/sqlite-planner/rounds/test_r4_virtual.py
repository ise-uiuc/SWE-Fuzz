import pytest

from test_r1_qpvtab import planner_extension
from test_r2_vtab import probe_extension


@pytest.mark.parametrize("mode", [0,2,4,6,8,10,12,14,4096])
@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM v WHERE (a,b)=(2,20) LIMIT 1 OFFSET 0", "2\n"),
    ("SELECT a FROM v WHERE (a,b) IS (2,20) LIMIT 1 OFFSET 0", "2\n"),
    ("SELECT a FROM v WHERE (a,b)=(2,20) ORDER BY a LIMIT 1", "2\n"),
    ("SELECT a FROM v WHERE (a,b) IN (VALUES(2,20),(3,30)) LIMIT 1 OFFSET 1", "3\n"),
    ("SELECT a FROM v WHERE a=b LIMIT 1", ""),
    ("SELECT a FROM v WHERE a=b/10 LIMIT 2 OFFSET 1", "2\n3\n"),
    ("SELECT a FROM v UNION ALL SELECT a FROM v LIMIT 2 OFFSET 4", "5\n1\n"),
    ("SELECT a FROM v UNION ALL SELECT a FROM v ORDER BY a LIMIT 3 OFFSET 2", "2\n2\n3\n"),
    ("SELECT DISTINCT a,b FROM v ORDER BY b,a", "1|10\n2|20\n3|30\n4|40\n5|50\n"),
    ("SELECT DISTINCT rowid,a FROM v ORDER BY a", "1|1\n2|2\n3|3\n4|4\n5|5\n"),
    ("SELECT a,count(*) FROM v GROUP BY a ORDER BY a DESC", "5|1\n4|1\n3|1\n2|1\n1|1\n"),
])
def test_virtual_vector_equality_and_compound_limits(run_cli, probe_extension, mode, query, expected):
    if mode & 4096:
        query = query.replace("rowid", "a")
    result = run_cli("-batch", ":memory:", stdin=f".load {probe_extension}\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\n{query};")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("condition,column,op,rhs", [
    ("17!=a", "a",68,"17"),
    ("17 IS NOT a", "a",69,"17"),
])
def test_commuted_virtual_auxiliary_constraints(run_cli, planner_extension, condition, column, op, rhs):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {planner_extension}
SELECT cn,op,rhs FROM qpvtab WHERE {condition} AND vn='aConstraint' AND cn='{column}' ORDER BY ix;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",f"{column}|{op}|{rhs}\n")
