"""Planner hints, partial indexes, and directions of indexed LIKE loops."""
import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b TEXT,c INTEGER);
INSERT INTO t VALUES(1,'xa',10),(2,'xb',20),(3,'yc',30),(4,'xd',40);
CREATE INDEX ta ON t(a); CREATE INDEX tc ON t(c);
CREATE INDEX tx ON t(abs(c));
CREATE INDEX ts ON t(a,b COLLATE NOCASE);
CREATE INDEX td ON t(b COLLATE NOCASE DESC);
CREATE INDEX partial ON t(c) WHERE a=1 AND b='xa';
CREATE TABLE u(a INTEGER,b TEXT,c INTEGER);
INSERT INTO u VALUES(2,'xb',20),(5,'xe',50);
CREATE INDEX ux ON u(a+1);
CREATE INDEX up ON u(a) WHERE b='xb';
ANALYZE;
UPDATE sqlite_stat1 SET stat='100000 1000 1' WHERE idx='ts';
UPDATE sqlite_stat1 SET stat='1 1' WHERE idx='ta';
ANALYZE sqlite_schema;
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT b FROM t INDEXED BY td WHERE b LIKE 'x%' ORDER BY b COLLATE NOCASE DESC", "xd\nxb\nxa\n"),
    ("SELECT b FROM t INDEXED BY td WHERE b LIKE 'x%' ORDER BY b COLLATE NOCASE", "xa\nxb\nxd\n"),
    ("SELECT b FROM t INDEXED BY ts WHERE a IN (1,2,4) AND b LIKE 'x%' ORDER BY a", "xa\nxb\nxd\n"),
    ("SELECT b FROM t INDEXED BY ts WHERE b LIKE 'x%' ORDER BY a,b COLLATE NOCASE", "xa\nxb\nxd\n"),
    ("SELECT a FROM t INDEXED BY tx WHERE abs(c)<30 ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t INDEXED BY tx WHERE likelihood(abs(c)=20,0.01) ORDER BY a", "2\n"),
    ("SELECT a FROM t INDEXED BY tc WHERE c>5 AND likelihood(c<30,0.5) ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t INDEXED BY tc WHERE likelihood(c>5,0.5) AND c<30 ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t WHERE a IN (1,2) ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t WHERE b='xa' ORDER BY a", "1\n"),
    ("SELECT a FROM t WHERE a=1 AND b='other' ORDER BY a", ""),
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a=u.a AND u.b='xb' ORDER BY u.a", "2|2\nNULL|5\n"),
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a=u.a ORDER BY u.a+1", "2|2\nNULL|5\n"),
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a=u.a WHERE u.a=2 OR u.a=5 ORDER BY u.a", "2|2\nNULL|5\n"),
    ("SELECT t.a,u.a FROM t CROSS JOIN u WHERE t.a=1 AND u.a=2", "1|2\n"),
    ("SELECT (SELECT sum(q.a)) FROM (SELECT a FROM t) q", "10\n"),
    ("SELECT (SELECT (SELECT sum(q.a))) FROM (SELECT a FROM t) q", "10\n"),
    ("SELECT (SELECT sum(q.a)) FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q", "17\n"),
    ("SELECT (SELECT sum(q.a)) FROM (SELECT a FROM (SELECT a FROM t)) q", "10\n"),
])
def test_index_constraint_analysis_and_codegen(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_constant_propagation_preserves_json_subtype_boundary(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a TEXT); INSERT INTO t VALUES('1'),('2');
SELECT json_array(a) FROM t WHERE a=json('1');
SELECT json_array(a) FROM t WHERE a=json_quote('1');
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", '["1"]\n')
