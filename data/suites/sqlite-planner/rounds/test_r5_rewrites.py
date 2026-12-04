"""SQL cases for flattening, outer-join rewriting, and accumulator selection."""
import pytest


SETUP = """
CREATE TABLE t(a INTEGER PRIMARY KEY,b INTEGER NOT NULL,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE TABLE u(a INTEGER PRIMARY KEY,b INTEGER NOT NULL,c TEXT);
INSERT INTO u VALUES(2,200,'Y'),(4,400,'W');
CREATE TABLE s(a INTEGER PRIMARY KEY,b INTEGER NOT NULL);
INSERT INTO s VALUES(2,2000),(5,5000);
"""


CASES = [
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 2)", "1\n2\n"),
    ("SELECT a FROM (SELECT a FROM t LIMIT 2) ORDER BY a", "1\n2\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a)", "1\n2\n3\n"),
    ("SELECT a FROM (SELECT a FROM t LIMIT -1) ORDER BY a DESC", "3\n2\n1\n"),
    ("SELECT a FROM (SELECT a FROM t LIMIT 2) WHERE a>1", "2\n"),
    ("SELECT group_concat(a) FROM (SELECT a FROM t ORDER BY a DESC)", "3,2,1\n"),
    ("SELECT sum(a),c FROM t", "6|x\n"),
    ("SELECT min(b),c FROM t", "10|x\n"),
    ("SELECT min(b) FILTER(WHERE a>9),c FROM t", "NULL|x\n"),
    ("SELECT max(b) FILTER(WHERE a<3),c FROM t", "20|y\n"),
    ("SELECT count(*),c FROM t WHERE a>9", "0|NULL\n"),
    ("SELECT min(b) OVER (),sum(a),c FROM t", "10|6|x\n"),
    ("SELECT t.a,q.x FROM t LEFT JOIN (SELECT a,7 AS x FROM (SELECT a FROM u)) q USING(a) ORDER BY t.a", "1|NULL\n2|7\n3|NULL\n"),
    ("SELECT t.a,q.x FROM t LEFT JOIN (SELECT a,7 AS x FROM (SELECT a,8 AS y FROM u)) q USING(a) WHERE q.x>0 ORDER BY t.a", "2|7\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON abs(u.a)=t.a WHERE u.b>0 ORDER BY t.a", "2|2\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON coalesce(u.a,0)=t.a WHERE u.b>0 ORDER BY t.a", "2|2\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON length(u.c)>0 AND u.a=t.a WHERE u.b>0 ORDER BY t.a", "2|2\n"),
    ("SELECT t.a FROM t LEFT JOIN u ON u.a=t.a WHERE u.a IS NULL AND u.b>0", ""),
    ("SELECT t.a FROM t LEFT JOIN u ON u.a=t.a LEFT JOIN s ON s.a=t.a ORDER BY t.a DESC", "3\n2\n1\n"),
    ("SELECT DISTINCT t.a FROM t LEFT JOIN u ON u.b>0 LEFT JOIN s ON s.a=t.a ORDER BY t.a DESC", "3\n2\n1\n"),
    ("SELECT t.a FROM t LEFT JOIN u ON u.a=t.a WHERE coalesce(u.b,0)>0 ORDER BY t.a", "2\n"),
    ("SELECT s.a FROM t LEFT JOIN u ON u.a=t.a RIGHT JOIN s ON s.a=t.a ORDER BY s.a", "2\n5\n"),
    ("SELECT s.a FROM t LEFT JOIN u ON u.a=t.a RIGHT JOIN s ON s.a=t.a WHERE s.b>0 ORDER BY s.a", "2\n5\n"),
    ("SELECT s.a FROM t JOIN (SELECT u.a FROM u LEFT JOIN s ON s.a=u.a) q ON q.a=t.a RIGHT JOIN s ON s.a=t.a ORDER BY s.a", "2\n5\n"),
    ("SELECT abs(q.a),u.a FROM (SELECT a FROM t ORDER BY a) q CROSS JOIN u WHERE u.a=2 ORDER BY q.a", "1|2\n2|2\n3|2\n"),
    ("SELECT abs(q.a),u.a FROM (SELECT a FROM t ORDER BY a LIMIT 2) q LEFT JOIN u USING(a) ORDER BY q.a", "1|NULL\n2|2\n"),
    ("SELECT abs(q.a),u.a FROM (SELECT a FROM t ORDER BY a) q JOIN u USING(a)", "2|2\n"),
    ("SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u) ORDER BY a", "1\n2\n3\n"),
    ("SELECT a FROM t WHERE EXISTS(SELECT 1) ORDER BY a", "1\n2\n3\n"),
    ("SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u,s WHERE u.a=s.a) ORDER BY a", "1\n2\n3\n"),
    ("SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u) ORDER BY a LIMIT 2 OFFSET 1", "2\n3\n"),
    ("SELECT q.a,(SELECT sum(q.a) FROM u) FROM (SELECT a FROM t) q", "1|6\n"),
    ("SELECT a FROM t UNION SELECT a FROM u ORDER BY a COLLATE NOCASE DESC", "4\n3\n2\n1\n"),
    ("SELECT row_number() OVER (ORDER BY a),a FROM t UNION SELECT row_number() OVER (ORDER BY a),a FROM u ORDER BY 2 COLLATE NOCASE", "1|1\n1|2\n2|2\n3|3\n2|4\n"),
]


@pytest.mark.parametrize("control", ["", "-OmitOrderBy", "-All"])
@pytest.mark.parametrize("query,expected", CASES)
def test_planner_rewrite_boundaries(run_cli, control, query, expected):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    banner = {"": "", "-OmitOrderBy": "+All -OmitOrderBy\n", "-All": "-All\n"}[control]
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=prefix+SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banner+expected)


def test_with_clause_does_not_shadow_update_target_or_trigger_schema(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2);
CREATE TABLE log(a);
CREATE TRIGGER tr AFTER UPDATE ON t BEGIN
 INSERT INTO log SELECT a FROM main.t WHERE a=new.a;
END;
WITH t AS (SELECT 99 AS a) UPDATE t SET a=a+10;
SELECT a FROM t ORDER BY a;
SELECT a FROM log ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "11\n12\n11\n12\n")
