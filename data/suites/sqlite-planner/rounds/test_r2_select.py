import pytest


SETUP = """
CREATE TABLE t(a INTEGER NOT NULL,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ab ON t(a,b);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a);
"""


@pytest.mark.parametrize("sql,expected", [
    ("SELECT json_group_array(json_object('a',a) ORDER BY b DESC) FROM t",
     '[{"a":3},{"a":2},{"a":1}]\n'),
    ("SELECT json_group_array(DISTINCT json_object('a',a) ORDER BY json_object('a',a)) FROM t",
     '[{"a":1},{"a":2},{"a":3}]\n'),
    ("SELECT json_group_object(c,json_array(a,b) ORDER BY a DESC) FROM t",
     '{"z":[3,30],"y":[2,20],"x":[1,10]}\n'),
    ("SELECT b%20,json_group_array(json_array(a) ORDER BY c DESC) FROM t GROUP BY b%20 ORDER BY 1",
     '0|[[2]]\n10|[[3],[1]]\n'),
    ("SELECT a FROM t WHERE a IN (SELECT a FROM t UNION SELECT a FROM u ORDER BY a LIMIT 2 OFFSET 1) ORDER BY a",
     "2\n3\n"),
    ("SELECT a FROM t WHERE (a,b) IN (SELECT a,b FROM t UNION ALL SELECT a,b FROM u ORDER BY a,b LIMIT 2 OFFSET 1) ORDER BY a",
     "2\n"),
    ("SELECT (SELECT a FROM t UNION ALL SELECT a FROM u ORDER BY a DESC LIMIT 1 OFFSET 1)", "3\n"),
    ("SELECT (SELECT a,b FROM t UNION ALL SELECT a,b FROM u ORDER BY a DESC LIMIT 1)=(4,40)", "1\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t UNION SELECT a FROM u ORDER BY a DESC LIMIT 3) SELECT a FROM q ORDER BY a",
     "2\n3\n4\n"),
    ("CREATE TABLE saved AS SELECT a,b FROM t UNION ALL SELECT a,b FROM u ORDER BY a DESC LIMIT 3; SELECT a,b FROM saved ORDER BY a,b",
     "2|20\n3|30\n4|40\n"),
    ("SELECT (SELECT b FROM t ORDER BY b DESC LIMIT 1 OFFSET 9)", "NULL\n"),
    ("SELECT (SELECT b FROM t ORDER BY b DESC LIMIT 1 OFFSET 1)", "20\n"),
    ("SELECT a FROM t WHERE a IS NULL", ""),
    ("SELECT a FROM t WHERE a=a AND a IS NOT NULL ORDER BY a", "1\n2\n3\n"),
    ("SELECT a,b FROM t INDEXED BY ab WHERE (a,b)>(SELECT a,b FROM u WHERE a=2) ORDER BY a", "3|30\n"),
    ("SELECT a,b FROM t INDEXED BY ab WHERE (a,b)<=(SELECT a,b FROM u WHERE a=2) ORDER BY a", "1|10\n2|20\n"),
    ("SELECT a,b FROM t INDEXED BY ab WHERE (a,b)>(1,'15') ORDER BY a", "2|20\n3|30\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 2) UNION ALL SELECT a FROM u ORDER BY a", "1\n2\n2\n4\n"),
    ("SELECT a FROM (SELECT a FROM t LIMIT 1 OFFSET 1)", "2\n"),
    ("SELECT q.a FROM u CROSS JOIN (SELECT a FROM t RIGHT JOIN u USING(a)) q ORDER BY q.a", "2\n2\n4\n4\n"),
    ("SELECT q.a FROM u CROSS JOIN (SELECT a FROM t UNION ALL SELECT a FROM t RIGHT JOIN u USING(a)) q ORDER BY q.a",
     "1\n1\n2\n2\n2\n2\n3\n3\n4\n4\n"),
    ("SELECT q.a,q.flag FROM u LEFT JOIN (SELECT a,TRUE flag FROM t) q ON u.a=q.a ORDER BY u.a", "2|1\nNULL|NULL\n"),
    ("SELECT q.a,q.flag FROM u LEFT JOIN (SELECT a,FALSE flag FROM t) q ON u.a=q.a ORDER BY u.a", "2|0\nNULL|NULL\n"),
    ("SELECT q.a FROM u LEFT JOIN (SELECT a,TRUE flag FROM t) q ON q.flag AND u.a=q.a ORDER BY u.a", "2\nNULL\n"),
    ("SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u WHERE u.a=t.a) AND EXISTS(SELECT 1 FROM u WHERE u.b=t.b) ORDER BY a", "2\n"),
    ("WITH q AS (SELECT a FROM t) SELECT a FROM main.t WHERE a IN q ORDER BY a", "1\n2\n3\n"),
    ("SELECT a FROM t WHERE (a,b)=(SELECT a,b FROM u WHERE a=2) ORDER BY a", "2\n"),
    ("SELECT a FROM t WHERE (SELECT a,b FROM u WHERE a=2)=(SELECT 2,20) ORDER BY a", "1\n2\n3\n"),
    ("WITH RECURSIVE q(a) AS (SELECT a FROM t WHERE a=1 UNION ALL SELECT a FROM (SELECT a FROM q UNION ALL SELECT 99) WHERE a<3) SELECT * FROM q", None),
])
@pytest.mark.parametrize("control", ["", ".testctrl optimizations -OmitOrderBy\n", ".testctrl optimizations -FlttnUnionAll\n"])
def test_select_destinations_and_flattening(run_cli, sql, expected, control):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=control + SETUP + sql + ";")
    if expected is None:
        assert result.exit_code == 1
        assert "circular reference: q" in result.stderr
    else:
        prefix = control.replace(".testctrl optimizations ", "+All ")
        assert (result.exit_code, result.stderr, result.stdout) == (0, "", prefix + expected)


@pytest.mark.parametrize("sql,message", [
    ("WITH q(a,b) AS (SELECT 1) SELECT * FROM q", "table q has 1 values for 2 columns"),
    ("WITH RECURSIVE q(a) AS (SELECT nonexistent FROM t UNION ALL SELECT a+1 FROM q WHERE a<3) SELECT * FROM q", "no such column: nonexistent"),
    ("SELECT sum(a) OVER () FROM t ORDER BY max(b)", "misuse of aggregate: max()"),
    ("SELECT row_number() OVER () FROM t ORDER BY sum(b)+1", "misuse of aggregate: sum()"),
    ("SELECT sum(a) OVER (ORDER BY a ROWS b PRECEDING) FROM t", "frame starting offset must be a non-negative integer"),
    ("CREATE TABLE x AS SELECT (1,2) AS pair", "row value misused"),
    ("SELECT * FROM t INNER BAD JOIN u", "unknown join type: INNER BAD"),
    ("SELECT * FROM t INNER BAD WRONG JOIN u", "unknown join type: INNER BAD WRONG"),
])
def test_select_analysis_errors(run_cli, sql, message):
    result = run_cli("-batch", ":memory:", stdin=SETUP + sql + ";")
    assert result.exit_code == 1
    assert message in result.stderr


def test_ordered_update_from_rowid_and_primary_key_tables(run_cli):
    sql = SETUP + """
CREATE TABLE w(a INTEGER PRIMARY KEY,b) WITHOUT ROWID;
INSERT INTO w SELECT a,b FROM t;
CREATE VIEW v AS SELECT * FROM t;
CREATE TRIGGER vu INSTEAD OF UPDATE ON v BEGIN
 UPDATE t SET b=new.b WHERE a=old.a;
END;
UPDATE w SET b=u.b+1 FROM u WHERE u.a=w.a;
UPDATE t SET b=u.b+2 FROM u WHERE u.a=t.a;
UPDATE v SET b=u.b+3 FROM u WHERE u.a=v.a;
SELECT a,b FROM w ORDER BY a;
SELECT a,b FROM t ORDER BY a;
"""
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|10\n2|21\n3|30\n1|10\n2|23\n3|30\n")
