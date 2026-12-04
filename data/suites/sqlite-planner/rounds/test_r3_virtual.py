import pytest

from test_r1_qpvtab import planner_extension
from test_r2_vtab import probe_extension


@pytest.mark.parametrize("condition", [
    "a LIKE '%x'", "a GLOB '*x'", "a REGEXP 'x'", "a MATCH 'x'",
    "a!=19", "a IS NOT 19", "a IS NOT NULL", "a IS NULL",
])
def test_virtual_limit_with_auxiliary_and_null_constraints(run_cli, planner_extension, condition):
    sql = f"""
.load {planner_extension}
SELECT cn,op,rhs FROM qpvtab WHERE {condition} AND vn='aConstraint' AND op IN (73,74)
LIMIT 20 OFFSET 0;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","|74|0\n|73|20\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM v WHERE (a,b)>(2,25) ORDER BY a", "3\n4\n5\n"),
    ("SELECT a FROM v WHERE (a,b)<(3,25) ORDER BY a", "1\n2\n"),
    ("SELECT a FROM v WHERE (a,b)>=(3,35) ORDER BY a", "4\n5\n"),
    ("SELECT a FROM v WHERE (a,b)<=(2,15) ORDER BY a", "1\n"),
    ("SELECT a FROM v WHERE a=2 OR b=40 ORDER BY a", "2\n4\n"),
    ("SELECT a FROM v WHERE a IN (1,2) OR b IN (30,40) ORDER BY a", "1\n2\n3\n4\n"),
    ("SELECT a FROM v WHERE a>2 AND b<50 ORDER BY a", "3\n4\n"),
    ("SELECT a FROM v ORDER BY a NULLS LAST LIMIT 2", "1\n2\n"),
    ("SELECT a FROM v ORDER BY a DESC NULLS FIRST LIMIT 2", "5\n4\n"),
    ("SELECT a FROM v ORDER BY a COLLATE NOCASE DESC LIMIT 2", "5\n4\n"),
    ("SELECT a FROM v ORDER BY b+0 DESC LIMIT 2", "5\n4\n"),
    ("SELECT a FROM v ORDER BY c,a DESC LIMIT 10", "5\n4\n3\n2\n1\n"),
    ("SELECT count(*) FROM v WHERE a=a", "5\n"),
    ("SELECT a FROM v WHERE a=b ORDER BY a", ""),
    ("SELECT a FROM v WHERE probe_equal(b,30) AND a>1 LIMIT 1 OFFSET 0", "3\n"),
])
@pytest.mark.parametrize("mode", [0,2,4,6,8,10,12,14,4096,4098])
def test_virtual_ranges_ordering_and_unique_plans(run_cli, probe_extension, mode, query, expected):
    r = run_cli("-batch", ":memory:", stdin=f".load {probe_extension}\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\n{query};")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


@pytest.mark.parametrize("mode", [0,2,8,4096])
@pytest.mark.parametrize("query,expected", [
    ("SELECT l.x,v.a FROM l LEFT JOIN v ON v.a=l.x WHERE v.b=20 ORDER BY l.x", "2|2\n"),
    ("SELECT l.x,v.a FROM l FULL JOIN v ON v.a=l.x WHERE v.b=20 ORDER BY l.x", "2|2\n"),
    ("SELECT l.x,v.a FROM l LEFT JOIN v ON v.a=l.x AND v.b>10 ORDER BY l.x", "2|2\n9|NULL\n"),
    ("SELECT l.x,v.a FROM l LEFT JOIN v ON v.a=l.x WHERE v.a IS NULL ORDER BY l.x", "9|NULL\n"),
])
def test_virtual_join_constraints_and_null_extension(run_cli, probe_extension, mode, query, expected):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE l(x); INSERT INTO l VALUES(2),(9);
{query};
""")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)
