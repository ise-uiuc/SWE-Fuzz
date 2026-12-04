import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b TEXT); INSERT INTO t VALUES(1,'x'),(2,'y'),(3,'z');
CREATE TABLE u(a INTEGER,b TEXT); INSERT INTO u VALUES(2,'Y'),(4,'W');
CREATE TABLE s(a INTEGER,c); INSERT INTO s VALUES(2,20),(5,50);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT EXISTS(SELECT DISTINCT a FROM t ORDER BY b)", "1\n"),
    ("SELECT EXISTS(SELECT a FROM t UNION SELECT a FROM u ORDER BY a)", "1\n"),
    ("SELECT EXISTS(SELECT a FROM t INTERSECT SELECT a FROM u ORDER BY a)", "1\n"),
    ("SELECT EXISTS(SELECT a FROM t EXCEPT SELECT a FROM u ORDER BY a)", "1\n"),
    ("SELECT a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) LIMIT 2", "1\n2\n"),
    ("SELECT DISTINCT a FROM (SELECT a FROM t LIMIT 2)", "1\n2\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a DESC) ORDER BY a", "1\n2\n3\n"),
    ("SELECT sum(a) FROM (SELECT a FROM t ORDER BY a)", "6\n"),
    ("SELECT a FROM (SELECT a FROM t UNION ALL SELECT a FROM u ORDER BY a LIMIT 3)", "1\n2\n2\n"),
    ("SELECT q.a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q ORDER BY q.a+0", "1\n2\n2\n3\n4\n"),
    ("SELECT q.a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q ORDER BY q.a LIMIT 3", "1\n2\n2\n"),
    ("SELECT a FROM (SELECT a FROM t UNION SELECT a FROM u) ORDER BY a COLLATE NOCASE", "1\n2\n3\n4\n"),
    ("SELECT b FROM t UNION SELECT b FROM u ORDER BY b COLLATE NOCASE,b", "W\nx\nY\ny\nz\n"),
    ("SELECT q.rowid FROM (SELECT a,rowid FROM t) q ORDER BY a", "1\n2\n3\n"),
    ("SELECT u.a,q.rowid FROM u LEFT JOIN (SELECT a,rowid FROM t) q USING(a) ORDER BY u.a", "2|2\n4|NULL\n"),
    ("SELECT u.a FROM u LEFT JOIN (SELECT a FROM t) q USING(a) WHERE q.a IS NULL ORDER BY u.a", "4\n"),
    ("SELECT * FROM t FULL JOIN u USING(a) FULL JOIN s USING(a) ORDER BY a", "1|x|NULL|NULL\n2|y|Y|20\n3|z|NULL|NULL\n4|NULL|W|NULL\n5|NULL|NULL|50\n"),
    ("SELECT a FROM t NATURAL FULL JOIN u NATURAL FULL JOIN s ORDER BY a,b", "1\n2\n2\n3\n4\n5\n"),
    ("SELECT t.a FROM t NATURAL JOIN generate_series(1,2) ORDER BY t.a,value", "1\n1\n2\n2\n3\n3\n"),
    ("SELECT count(*) FROM t NATURAL JOIN s", "1\n"),
    ("SELECT a FROM (SELECT * FROM t) WHERE a>1 ORDER BY a", "2\n3\n"),
    ("WITH q AS (SELECT a FROM t) SELECT t.a FROM t,q WHERE t.a=q.a ORDER BY t.a", "1\n2\n3\n"),
    ("WITH q AS (SELECT a FROM t) SELECT a FROM q NOT INDEXED ORDER BY a", "1\n2\n3\n"),
    ("WITH RECURSIVE q(a) AS (SELECT a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) WHERE a=1 UNION ALL SELECT a+1 FROM q WHERE a<3) SELECT a FROM q", "1\n2\n3\n"),
    ("WITH RECURSIVE q(a) AS (SELECT a FROM t WHERE a<3 UNION SELECT a FROM u WHERE a<3 UNION SELECT a+1 FROM q WHERE a<4 ORDER BY 1 DESC) SELECT a FROM q", "2\n3\n4\n1\n"),
])
@pytest.mark.parametrize("control", ["", "-OmitOrderBy", "-ExistsToJoin"])
def test_select_rewrite_boundaries(run_cli, query, expected, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = f"+All {control}\n" if control else ""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=prefix+SETUP+query+";")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",output+expected)


@pytest.mark.parametrize("query,message", [
    ("WITH q AS (SELECT 1) SELECT * FROM q(1)", "'q' is not a function"),
    ("WITH q AS (SELECT 1) SELECT * FROM q INDEXED BY nonexistent", 'no such index: "nonexistent"'),
    ("SELECT * FROM t(1)", "'t' is not a function"),
    ("SELECT * FROM t,u FULL JOIN s USING(a)", "ambiguous reference to a in USING()"),
    ("SELECT * FROM t JOIN u USING(a) FULL JOIN s USING(b)", "cannot join using column b - column not present in both tables"),
    ("WITH RECURSIVE q(a) AS (VALUES(1) UNION ALL SELECT x.a FROM q x,q y) SELECT * FROM q", "multiple references to recursive table: q"),
    ("WITH RECURSIVE q(a) AS (VALUES(1) UNION ALL SELECT a FROM q WHERE EXISTS(SELECT 1 FROM q)) SELECT * FROM q", "multiple recursive references: q"),
    ("SELECT * FROM generate_series(s.c,30) LEFT JOIN s ON 1", "table-function argument references tables to its right"),
])
def test_select_and_join_rejections(run_cli, query, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP+query+";")
    assert r.exit_code == 1
    assert message in r.stderr


def test_persistent_and_temporary_view_permissions(run_cli):
    r = run_cli("-batch", ":memory:", stdin=SETUP+"""
CREATE VIEW v AS SELECT a FROM t;
CREATE TEMP VIEW tv AS SELECT a FROM t;
.dbconfig enable_view off
SELECT a FROM tv ORDER BY a;
SELECT a FROM v;
""")
    assert r.exit_code == 1
    assert r.stdout == "        enable_view off\n1\n2\n3\n"
    assert 'access to view "v" prohibited' in r.stderr


def test_duplicate_and_boolean_column_names(run_cli):
    r = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER PRIMARY KEY,b); INSERT INTO t VALUES(7,8);
CREATE TABLE x AS SELECT a,a,a AS 'a:1',b AS '',b AS TRUE,b AS FALSE FROM t;
SELECT cid,name FROM pragma_table_info('x') ORDER BY cid;
SELECT * FROM x;
CREATE TABLE y AS SELECT rowid,t.rowid,a,b FROM t;
SELECT name FROM pragma_table_info('y') ORDER BY cid;
""")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","0|a\n1|a:1\n2|a:2\n3|\n4|column5\n5|column6\n7|7|7|8|8|8\na\na:1\na:2\nb\n")


def test_empty_duplicate_column_names(run_cli):
    r = run_cli("-batch", ":memory:", stdin="CREATE TABLE saved AS SELECT 1 AS '',2 AS ''; SELECT cid,quote(name) FROM pragma_table_info('saved') ORDER BY cid; SELECT * FROM saved;")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","0|''\n1|':1'\n1|2\n")


def test_cte_cursor_depth_limit(run_cli):
    # Each layer refers to its predecessor twice, consuming additional cursors.
    ctes = ["q0 AS (SELECT 1 a)"] + [f"q{i} AS (SELECT x.a FROM q{i-1} x,q{i-1} y)" for i in range(1,7)]
    r = run_cli("-batch", ":memory:", stdin=".limit expr_depth 30\nWITH "+",".join(ctes)+" SELECT * FROM q6;")
    assert r.exit_code == 1
    assert r.stdout == ""
    assert "VIEWs and/or subqueries nested too deep" in r.stderr
