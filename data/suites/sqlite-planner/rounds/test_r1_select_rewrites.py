import pytest

from test_r1_planner import SETUP as BASE


SETUP = BASE + """
CREATE TABLE x(k INTEGER,x TEXT); INSERT INTO x VALUES(1,'x1'),(2,'x2');
CREATE TABLE y(k INTEGER,y TEXT); INSERT INTO y VALUES(2,'y2'),(3,'y3');
CREATE TABLE z(k INTEGER,z TEXT); INSERT INTO z VALUES(1,'z1'),(3,'z3'),(4,'z4');
CREATE UNIQUE INDEX xk ON x(k); CREATE UNIQUE INDEX yk ON y(k); CREATE UNIQUE INDEX zk ON z(k);
CREATE VIEW v AS SELECT * FROM t;
CREATE VIEW vd AS SELECT DISTINCT a FROM t;
CREATE VIEW vu AS SELECT id FROM t UNION ALL SELECT id FROM r;
"""
CASES = [
    ("SELECT * FROM x NATURAL JOIN y", "2|x2|y2\n"),
    ("SELECT * FROM x NATURAL LEFT JOIN y ORDER BY k", "1|x1|NULL\n2|x2|y2\n"),
    ("SELECT * FROM x NATURAL RIGHT JOIN y ORDER BY k", "2|x2|y2\n3|NULL|y3\n"),
    ("SELECT * FROM x NATURAL FULL JOIN y ORDER BY k", "1|x1|NULL\n2|x2|y2\n3|NULL|y3\n"),
    ("SELECT * FROM x FULL JOIN y USING(k) FULL JOIN z USING(k) ORDER BY k", "1|x1|NULL|z1\n2|x2|y2|NULL\n3|NULL|y3|z3\n4|NULL|NULL|z4\n"),
    ("SELECT * FROM (x JOIN y USING(k)) LEFT JOIN z USING(k)", "2|x2|y2|NULL\n"),
    ("SELECT x.*,y.* FROM (x JOIN y USING(k))", "2|x2|2|y2\n"),
    ("SELECT x.rowid,y.rowid FROM (x JOIN y USING(k))", "2|1\n"),
    ("SELECT * FROM (x FULL JOIN y USING(k)) JOIN z USING(k) ORDER BY k", "1|x1|NULL|z1\n3|NULL|y3|z3\n"),
    ("SELECT x.*,z.* FROM (x LEFT JOIN y USING(k)) LEFT JOIN z USING(k) ORDER BY x.k", "1|x1|1|z1\n2|x2|NULL|NULL\n"),
    ("SELECT * FROM x NATURAL JOIN (SELECT 7 AS other)", "1|x1|7\n2|x2|7\n"),
    ("SELECT k FROM x LEFT JOIN y USING(k) ORDER BY k", "1\n2\n"),
    ("SELECT DISTINCT x.k FROM x LEFT JOIN t ON t.a=x.k ORDER BY x.k", "1\n2\n"),
    ("SELECT x.k FROM x LEFT JOIN (SELECT id,a+1 n FROM t) q ON q.id=x.k ORDER BY x.k", "1\n2\n"),
    ("SELECT x.k,q.n FROM x LEFT JOIN (SELECT id,a+1 n FROM t WHERE id=2) q ON q.id=x.k ORDER BY x.k", "1|NULL\n2|2\n"),
    ("SELECT x.k,q.id FROM x LEFT JOIN (SELECT t.id FROM t JOIN r ON r.a=t.a) q ON q.id=x.k ORDER BY x.k", "1|1\n2|2\n"),
    ("SELECT DISTINCT x.k,q.a FROM x LEFT JOIN (SELECT id,a FROM t) q ON q.id=x.k ORDER BY x.k", "1|1\n2|1\n"),
    ("SELECT x.k,q.id FROM x RIGHT JOIN (SELECT id FROM t WHERE id<4) q ON x.k=q.id ORDER BY q.id", "1|1\n2|2\nNULL|3\n"),
    ("SELECT z.k,q.k FROM z JOIN (SELECT k FROM x FULL JOIN y USING(k)) q USING(k) ORDER BY z.k", "1|1\n3|3\n"),
    ("SELECT count(*) FROM t", "6\n"),
    ("SELECT count(*) FROM t NOT INDEXED", "6\n"),
    ("SELECT count(*) FROM w", "5\n"),
    ("SELECT count(*) FROM vu", "9\n"),
    ("SELECT count(*) FROM (SELECT id FROM t UNION ALL SELECT id FROM r UNION ALL SELECT k FROM x)", "11\n"),
    ("SELECT count(*) FROM (SELECT DISTINCT a FROM t UNION ALL SELECT a FROM r)", "7\n"),
    ("SELECT count(*) FROM (SELECT count(*) FROM t UNION ALL SELECT count(*) FROM r)", "2\n"),
    ("SELECT count(*) FROM (SELECT id FROM t WHERE id<3 UNION ALL SELECT id FROM r)", "5\n"),
    ("SELECT count(*) FROM (SELECT id FROM t UNION ALL SELECT id FROM r LIMIT 3)", "3\n"),
    ("SELECT sum(id) FROM (SELECT id FROM t ORDER BY id)", "21\n"),
    ("SELECT id FROM (SELECT id FROM t ORDER BY id LIMIT 3) LIMIT 1", "1\n"),
    ("SELECT DISTINCT id FROM (SELECT id FROM t ORDER BY id LIMIT 3) ORDER BY id", "1\n2\n3\n"),
    ("SELECT count(*) FROM (SELECT id FROM t ORDER BY id LIMIT 3)", "3\n"),
    ("SELECT q.id,x.k FROM (SELECT id FROM t ORDER BY id LIMIT 3) q JOIN x ON x.k=q.id ORDER BY q.id", "1|1\n2|2\n"),
    ("SELECT id FROM (SELECT id FROM t ORDER BY id LIMIT 2) UNION ALL SELECT id FROM r ORDER BY id", "1\n1\n2\n2\n3\n"),
    ("SELECT q.id,x.k FROM (SELECT id FROM t UNION ALL SELECT id FROM r) q JOIN x ON x.k=q.id ORDER BY q.id", "1|1\n1|1\n2|2\n2|2\n"),
    ("SELECT q.id FROM x JOIN (SELECT id FROM r UNION ALL SELECT id FROM t) q ON q.id=x.k ORDER BY q.id", "1\n1\n2\n2\n"),
    ("SELECT id FROM (SELECT id FROM t UNION ALL SELECT id FROM r) ORDER BY id+1 LIMIT 3", "1\n1\n2\n"),
    ("SELECT id FROM (SELECT id FROM t UNION ALL SELECT CAST(id AS TEXT) FROM r) WHERE CAST(id AS INTEGER)=2 ORDER BY id", "2\n2\n"),
    ("SELECT id FROM (SELECT id FROM t UNION ALL SELECT id FROM r ORDER BY id) WHERE id=2", "2\n2\n"),
    ("SELECT a FROM vd u JOIN vd v USING(a) WHERE a>1 ORDER BY a", "2\n3\n"),
    ("SELECT u.a FROM vd u JOIN vd v ON u.a=v.a WHERE u.a=1", "1\n"),
    ("SELECT v.id FROM v JOIN r ON v.a=r.a WHERE v.id=3", "3\n"),
    ("SELECT a,count(DISTINCT b) FROM t GROUP BY a ORDER BY a", "NULL|0\n1|2\n2|2\n3|1\n"),
    ("SELECT a,sum(DISTINCT c) FROM t NOT INDEXED GROUP BY a ORDER BY a", "NULL|60\n1|30\n2|30\n3|50\n"),
    ("SELECT a+1,sum(a+1) FROM t GROUP BY a+1 ORDER BY 1", "NULL|NULL\n2|4\n3|6\n4|4\n"),
    ("SELECT sum(a+1) FROM t INDEXED BY tx", "14\n"),
    ("SELECT count(DISTINCT a) FROM t", "3\n"),
    ("SELECT DISTINCT id FROM t ORDER BY id", "1\n2\n3\n4\n5\n6\n"),
    ("SELECT DISTINCT k,x FROM x ORDER BY k", "1|x1\n2|x2\n"),
    ("SELECT c,min(id) FILTER(WHERE id>99) FROM t GROUP BY c ORDER BY c", "NULL|NULL\n10|NULL\n20|NULL\n30|NULL\n50|NULL\n60|NULL\n"),
    ("SELECT id,max(c) FILTER(WHERE c<0) FROM t", "1|NULL\n"),
    ("SELECT a,sum(c) FROM t GROUP BY a HAVING a=1", "1|30\n"),
    ("SELECT a FROM t GROUP BY a HAVING a>1 ORDER BY a", "2\n3\n"),
    ("SELECT q.a FROM (SELECT a,sum(c) AS s FROM t GROUP BY a HAVING sum(c)>20) q WHERE a<3 ORDER BY a", "1\n2\n"),
    ("WITH q AS MATERIALIZED (SELECT * FROM t) SELECT id FROM q WHERE id=2 UNION ALL SELECT id FROM q WHERE id=4 ORDER BY id", "2\n4\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1),(2) UNION ALL SELECT x+2 FROM q WHERE x<4) SELECT x FROM q ORDER BY x", "1\n2\n3\n4\n5\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION SELECT x+1 FROM q WHERE x<3 UNION SELECT x+2 FROM q WHERE x<2) SELECT x FROM q ORDER BY x", "1\n2\n3\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT 1 FROM r WHERE (r.a=t.a OR r.id=t.id) AND r.id>1) ORDER BY id", "2\n3\n4\n"),
    ("SELECT a FROM (SELECT a COLLATE NOCASE a FROM t UNION SELECT a FROM r) WHERE a=2", "2\n"),
    ("SELECT id FROM t WHERE (a,c) IN (SELECT a,row_number() OVER (ORDER BY id) FROM t) ORDER BY id", ""),
    ("SELECT id FROM t WHERE (a,c) IN (SELECT a,max(c) FROM t GROUP BY a) ORDER BY id", "2\n3\n5\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("control", ["", ".testctrl optimizations 0xffffffff\n"])
def test_select_rewriting(run_cli, query, expected, control):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=control + SETUP + query + ";\n")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", ("-All\n" if control else "") + expected)


@pytest.mark.parametrize("query,message", [
    ("SELECT * FROM x,y RIGHT JOIN z USING(k)", "ambiguous reference to k in USING()"),
    ("SELECT * FROM x JOIN y ON x.k=y.k USING(k)", "near \"USING\": syntax error"),
    ("WITH RECURSIVE q(x) AS (SELECT x FROM q UNION ALL SELECT 1) SELECT * FROM q", "circular reference: q"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT a.x+b.x FROM q a,q b) SELECT * FROM q", "multiple references to recursive table: q"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT (SELECT x FROM q)) SELECT * FROM q", "circular reference: q"),
    ("WITH q AS (SELECT 1) SELECT * FROM q INDEXED BY abc", "no such index: \"abc\""),
])
def test_join_and_cte_errors(run_cli, query, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP + query + ";")
    assert r.exit_code == 1
    assert message in r.stderr


@pytest.mark.parametrize("short,full,expected", [
    (1,0,"k|x|y\n2|x2|y2\n"),
    (0,1,"x.k|x.x|y.y\n2|x2|y2\n"),
    (0,0,"k|x|y\n2|x2|y2\n"),
])
def test_column_name_pragmas(run_cli, short, full, expected):
    r = run_cli("-batch", "-header", ":memory:", stdin=SETUP + f"PRAGMA short_column_names={short}; PRAGMA full_column_names={full}; SELECT * FROM x JOIN y USING(k);")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_rename_views_with_nested_joins_and_windows(run_cli):
    sql = SETUP + """
CREATE VIEW j AS SELECT * FROM (x FULL JOIN y USING(k));
CREATE VIEW win AS SELECT id,a,sum(c) OVER (PARTITION BY a ORDER BY id ROWS 1 PRECEDING) AS total FROM t;
ALTER TABLE x RENAME COLUMN x TO renamed;
ALTER TABLE t RENAME COLUMN c TO amount;
ALTER TABLE t RENAME TO renamed_table;
SELECT * FROM j ORDER BY k;
SELECT id,total FROM win ORDER BY id;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|x1|NULL\n2|x2|y2\n3|NULL|y3\n1|10\n2|30\n3|30\n4|30\n5|50\n6|60\n")
