import pytest

from test_r1_planner import SETUP
from test_r1_qpvtab import planner_extension
from test_r1_windows import SETUP as WINDOW_SETUP


@pytest.mark.parametrize("disabled", [False,True])
def test_large_in_seekscan_and_inner_loop(run_cli, disabled):
    sql = (".testctrl optimizations -SeekScan\n" if disabled else "") + """
CREATE TABLE s(id INTEGER PRIMARY KEY,a,b,c);
WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<5000)
INSERT INTO s SELECT x,x%4,x,x%10 FROM q;
CREATE INDEX si ON s(a,b,c);
CREATE TABLE outer_table(k); INSERT INTO outer_table VALUES(1);
ANALYZE;
"""
    values = ",".join(map(str,range(1,10001)))
    sql += f"SELECT count(*) FROM s INDEXED BY si WHERE a=1 AND b IN ({values});"
    sql += f"SELECT count(*) FROM outer_table CROSS JOIN s INDEXED BY si WHERE a=outer_table.k AND b IN ({values}) AND c>=5;"
    sql += f"SELECT count(*) FROM s INDEXED BY si WHERE a IN (0,1) AND b IN ({values});"
    r = run_cli("-batch", ":memory:", stdin=sql)
    # Of residues 1, 5, 9, 13, 17 modulo 20, three satisfy c >= 5.
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",("+All -SeekScan\n" if disabled else "")+"1250\n750\n2500\n")


def test_multiple_bloom_filters_and_automatic_index_pruning(run_cli):
    sql = """
CREATE TABLE f(id INTEGER PRIMARY KEY,a,b);
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<999)
INSERT INTO f SELECT x,x%100,x%90 FROM q;
CREATE TABLE d(id INTEGER PRIMARY KEY,a);
CREATE TABLE e(id INTEGER PRIMARY KEY);
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<9) INSERT INTO d SELECT x,x FROM q;
INSERT INTO e SELECT id FROM d;
CREATE INDEX da ON d(a);
ANALYZE;
.eqp on
SELECT count(*),sum(f.id) FROM f CROSS JOIN d CROSS JOIN e WHERE f.a=d.a AND f.b=e.id AND d.id<5 AND e.id<5;
.eqp off
CREATE TABLE l(a);
CREATE TABLE r(a,b);
CREATE TABLE m(b PRIMARY KEY);
INSERT INTO m VALUES(0),(1),(2),(3),(4);
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<99) INSERT INTO l SELECT x%10 FROM q;
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<49) INSERT INTO r SELECT x%10,x%10 FROM q;
SELECT count(*) FROM l CROSS JOIN r CROSS JOIN m WHERE l.a=r.a AND r.b=m.b;
"""
    wanted = [i for i in range(1000) if i%100<5 and i%90<5]
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert "BLOOM FILTER ON d (a=?)" in r.stdout
    assert "BLOOM FILTER ON e (id=?)" in r.stdout
    assert r.stdout.endswith(f"{len(wanted)}|{sum(wanted)}\n250\n")


def test_cte_nesting_limit(run_cli):
    definitions = ["q0 AS (SELECT 1 x)"] + [f"q{i} AS (SELECT x FROM q{i-1})" for i in range(1,15)]
    r = run_cli("-batch", ":memory:", stdin=".limit expr_depth 10\nWITH " + ",".join(definitions) + " SELECT * FROM q14;")
    assert r.exit_code == 1
    assert "VIEWs and/or subqueries nested too deep" in r.stderr


@pytest.mark.parametrize("sql,expected", [
    ("SELECT a,b FROM qpvtab(1) WHERE (a,b)=(1,2) LIMIT 1", "1|2\n"),
    ("SELECT a,b FROM qpvtab(1) WHERE (a,b) IS (1,2) LIMIT 1 OFFSET 1", "1|2\n"),
    ("SELECT a FROM qpvtab WHERE a LIKE 'a%' LIMIT 1", "a\n"),
    ("SELECT a FROM qpvtab WHERE a LIKE 'a_' LIMIT 1", ""),
    ("SELECT a FROM qpvtab WHERE a IS NOT NULL LIMIT 1", "a\n"),
    ("SELECT a FROM qpvtab ORDER BY a NULLS LAST LIMIT 1", "a\n"),
    ("SELECT a FROM qpvtab WHERE a=upper('a') LIMIT 1", "a\n"),
    ("SELECT a FROM qpvtab WHERE a=(SELECT 'a') LIMIT 1", "a\n"),
])
def test_virtual_limit_term_analysis(run_cli, planner_extension, sql, expected):
    r = run_cli("-batch", ":memory:", stdin=f".load {planner_extension}\n" + sql + ";")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


@pytest.mark.parametrize("second,message", [("1.5","second argument to nth_value must be a positive integer"), ("'bad'","second argument to nth_value must be a positive integer"), ("NULL","second argument to nth_value must be a positive integer")])
def test_nth_value_exclusion_type_validation(run_cli, second, message):
    sql = WINDOW_SETUP + f"SELECT nth_value(v,{second}) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING EXCLUDE NO OTHERS) FROM t;"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 1
    assert message in r.stderr


def test_nth_value_float_and_text_positive_in_full_scan(run_cli):
    sql = WINDOW_SETUP + """
SELECT id,nth_value(v,2.0) OVER w,nth_value(v,'2') OVER w
FROM t WINDOW w AS (ORDER BY id ROWS UNBOUNDED PRECEDING EXCLUDE NO OTHERS) ORDER BY id;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|NULL|NULL\n2|3|3\n3|3|3\n4|3|3\n5|3|3\n6|3|3\n")


def test_table_index_reverse_distinct_and_outer_in(run_cli):
    sql = SETUP + """
CREATE INDEX ridb ON r(id,b);
SELECT r.id,t.id FROM r LEFT JOIN t INDEXED BY ta ON t.a=r.a AND t.b IN ('alpha','beta') ORDER BY r.id,t.id;
SELECT r.id,t.id FROM r LEFT JOIN t INDEXED BY ta ON (t.a=1 AND t.b='alpha') OR (t.a=2 AND t.b='beta') ORDER BY r.id,t.id;
SELECT a,b FROM w WHERE a=1 OR c=50 ORDER BY a,b;
SELECT id FROM t WHERE (a,b,c) IN (SELECT a,b,c FROM t ORDER BY 1,3,2) ORDER BY id;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|1\n2|3\n3|NULL\n1|1\n1|3\n2|1\n2|3\n3|1\n3|3\n1|Alpine\n1|alpha\n3|charlie\n1\n2\n3\n5\n")
