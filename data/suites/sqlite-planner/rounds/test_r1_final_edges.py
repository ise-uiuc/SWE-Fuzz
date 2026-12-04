import pytest


def test_simple_count_query_plans(run_cli):
    sql = """
CREATE TABLE t(a,b);
INSERT INTO t VALUES(1,'x'),(2,'y'),(3,'z');
.eqp on
SELECT count(*) FROM t;
CREATE INDEX ti ON t(a);
SELECT count(*) FROM t;
.eqp off
CREATE TABLE w(a,b,c,d,e,PRIMARY KEY(a,b)) WITHOUT ROWID;
INSERT INTO w VALUES(1,2,'x','long','data'),(3,4,'y','long','data');
.eqp on
SELECT count(*) FROM w;
CREATE INDEX wi ON w(c);
SELECT count(*) FROM w;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code, r.stderr, r.stdout) == (0, "",
        "QUERY PLAN\n`--SCAN t\n3\n"
        "QUERY PLAN\n`--SCAN t USING COVERING INDEX ti\n3\n"
        "QUERY PLAN\n`--SCAN w\n2\n"
        "QUERY PLAN\n`--SCAN w USING COVERING INDEX wi\n2\n")


@pytest.mark.parametrize("ordering", ["", "ORDER BY a", "ORDER BY a DESC"])
def test_reverse_materialized_cte(run_cli, ordering):
    sql = f"""
PRAGMA reverse_unordered_selects=ON;
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2),(3);
WITH q AS MATERIALIZED (SELECT a FROM t {ordering}) SELECT a FROM q;
"""
    expected = "1\n2\n3\n" if ordering == "ORDER BY a" else "3\n2\n1\n"
    if not ordering:
        # The insertion scan and the materialized-table scan both reverse.
        expected = "1\n2\n3\n"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


@pytest.mark.parametrize("tail", [
    "ORDER BY 1,3,2", "ORDER BY b+0,1,3", "GROUP BY 1,2,3 ORDER BY 3,1",
    "UNION SELECT 2,20,200 ORDER BY 1,3,2",
])
def test_reduced_vector_in_order_columns(run_cli, tail):
    sql = f"""
CREATE TABLE t(a,b,c);
INSERT INTO t VALUES(1,10,100),(2,20,200),(3,30,300),(1,99,100);
CREATE INDEX ti ON t(c,a);
CREATE TABLE rhs(a,b,c);
INSERT INTO rhs VALUES(1,10,100),(2,20,200);
SELECT a,b,c FROM t INDEXED BY ti
WHERE (a,b,c) IN (SELECT a,b,c FROM rhs {tail}) ORDER BY a;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "1|10|100\n2|20|200\n")


def test_independent_inner_bloom_filters(run_cli):
    sql = """
CREATE TABLE f(id INTEGER PRIMARY KEY,a,b);
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<999)
INSERT INTO f SELECT x,x%100,x%90 FROM q;
CREATE TABLE d(id INTEGER PRIMARY KEY,a); CREATE TABLE e(id INTEGER PRIMARY KEY);
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<9)
INSERT INTO d SELECT x,x FROM q;
INSERT INTO e SELECT id FROM d;
CREATE INDEX da ON d(a); ANALYZE;
.eqp on
SELECT count(*),sum(f.id) FROM f CROSS JOIN d JOIN e ON f.b=e.id
WHERE f.a=d.a AND d.id<5 AND e.id<5;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert "BLOOM FILTER ON d (a=?)" in r.stdout
    assert "BLOOM FILTER ON e (id=?)" in r.stdout
    assert r.stdout.endswith("10|4520\n")


@pytest.mark.parametrize("query,message", [
    ("SELECT nonexistent.* FROM t", "no such table: nonexistent"),
    ("UPDATE t SET a=1 FROM t", "target object/alias may not appear in FROM clause: t"),
    ("UPDATE t AS x SET a=1 FROM t AS x", "target object/alias may not appear in FROM clause: x"),
])
def test_select_expansion_and_update_alias_errors(run_cli, query, message):
    r = run_cli("-batch", ":memory:", stdin="CREATE TABLE t(a);" + query + ";")
    assert r.exit_code == 1
    assert message in r.stderr


def test_long_names_and_nested_using_expansion(run_cli):
    sql = """
.headers on
PRAGMA short_column_names=OFF;
PRAGMA full_column_names=ON;
CREATE TABLE l(a,b); CREATE TABLE r(a,c); CREATE TABLE s(a,d);
INSERT INTO l VALUES(1,'L'); INSERT INTO r VALUES(1,'R'); INSERT INTO s VALUES(1,'S');
SELECT * FROM (l JOIN r USING(a)) JOIN s USING(a);
SELECT l.* FROM (l JOIN r USING(a)) JOIN s USING(a);
CREATE VIEW v AS SELECT * FROM (l JOIN r USING(a)) JOIN s USING(a);
ALTER TABLE l RENAME COLUMN b TO renamed;
SELECT * FROM v;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code, r.stderr, r.stdout) == (0, "",
        "l.a|l.b|r.c|s.d\n1|L|R|S\nl.a|l.b\n1|L\n"
        "v.a|v.renamed|v.c|v.d\n1|L|R|S\n")


def test_aliased_nested_join_star_and_table_star(run_cli):
    sql = """
CREATE TABLE l(a,b); CREATE TABLE r(a,c); CREATE TABLE s(a,d);
INSERT INTO l VALUES(1,'L'),(2,'M');
INSERT INTO r VALUES(1,'R'),(3,'N');
INSERT INTO s VALUES(1,'S'),(4,'T');
SELECT * FROM (l JOIN r USING(a)) AS x JOIN s USING(a);
SELECT l.* FROM (l JOIN r USING(a)) AS x JOIN s USING(a);
SELECT * FROM ((l JOIN r USING(a)) AS y JOIN s USING(a)) AS x;
SELECT * FROM (l FULL JOIN r USING(a)) AS x FULL JOIN s USING(a) ORDER BY a;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code, r.stderr, r.stdout) == (0, "",
        "1|L|R|S\n1|L\n1|L|R|S\n"
        "1|L|R|S\n2|M|NULL|NULL\n3|NULL|N|NULL\n4|NULL|NULL|T\n")
