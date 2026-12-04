import pytest


SETUP = """
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b TEXT,c INTEGER);
INSERT INTO t VALUES (1,1,'alpha',10),(2,1,'Alpine',20),(3,2,'beta',30),
 (4,2,'bravo',NULL),(5,3,'charlie',50),(6,NULL,NULL,60);
CREATE INDEX ta ON t(a,b,c);
CREATE INDEX tb ON t(b COLLATE NOCASE);
CREATE INDEX tc ON t(c DESC) WHERE c IS NOT NULL;
CREATE INDEX tx ON t(a+1,lower(b));
CREATE TABLE r(id INTEGER PRIMARY KEY,a,b);
INSERT INTO r VALUES (1,1,'one'),(2,2,'two'),(3,4,'four');
CREATE TABLE w(a,b,c,PRIMARY KEY(a,b)) WITHOUT ROWID;
INSERT INTO w SELECT a,b,c FROM t WHERE a IS NOT NULL;
CREATE INDEX wc ON w(c);
"""


CASES = [
    ("SELECT id FROM t WHERE a BETWEEN 1 AND 2 ORDER BY id", "1\n2\n3\n4\n"),
    ("SELECT id FROM t WHERE a=1 OR a=3 OR a=1 ORDER BY id", "1\n2\n5\n"),
    ("SELECT id FROM t WHERE a=1 OR c=50 OR id=4 ORDER BY id", "1\n2\n4\n5\n"),
    ("SELECT id FROM t WHERE (a=1 AND c>10) OR (a=2 AND c<40) ORDER BY id", "2\n3\n"),
    ("SELECT id FROM t WHERE a>1 OR a>=2 ORDER BY id", "3\n4\n5\n"),
    ("SELECT id FROM t WHERE a<2 OR 2<a ORDER BY id", "1\n2\n5\n"),
    ("SELECT id FROM t WHERE (a=1 OR a=2) AND c IS NOT NULL ORDER BY id", "1\n2\n3\n"),
    ("SELECT id FROM t WHERE b LIKE 'al%' ORDER BY id", "1\n2\n"),
    ("SELECT id FROM t WHERE b LIKE 'a_%' ORDER BY id", "1\n2\n"),
    ("SELECT id FROM t WHERE b LIKE '%a' ORDER BY id", "1\n3\n"),
    ("SELECT id FROM t WHERE b LIKE '' ORDER BY id", ""),
    ("SELECT id FROM t WHERE b LIKE 'a\\_%' ESCAPE '\\' ORDER BY id", ""),
    ("SELECT id FROM t WHERE b GLOB 'b*' ORDER BY id", "3\n4\n"),
    ("SELECT id FROM t WHERE b GLOB '[ab]*' ORDER BY id", "1\n3\n4\n"),
    ("SELECT id FROM t WHERE a IN (1,3,NULL) ORDER BY id", "1\n2\n5\n"),
    ("SELECT id FROM t WHERE a IN (SELECT a FROM r) ORDER BY id", "1\n2\n3\n4\n"),
    ("SELECT id FROM t WHERE a NOT IN (SELECT a FROM r) ORDER BY id", "5\n"),
    ("SELECT id FROM t WHERE a IN (SELECT a FROM r WHERE r.id=t.id) ORDER BY id", "1\n"),
    ("SELECT id FROM t WHERE (a,b)=(1,'alpha')", "1\n"),
    ("SELECT id FROM t WHERE (a,c) IS (2,NULL)", "4\n"),
    ("SELECT id FROM t WHERE (a,b) IN (VALUES(1,'alpha'),(3,'charlie')) ORDER BY id", "1\n5\n"),
    ("SELECT id FROM t WHERE (a,c) IN (SELECT a,c FROM w) ORDER BY id", "1\n2\n3\n5\n"),
    ("SELECT id FROM t WHERE (a,c) IN (SELECT a,c FROM w UNION SELECT 9,9) ORDER BY id", "1\n2\n3\n5\n"),
    ("SELECT id FROM t WHERE (a,b)>(1,'alpha') AND (a,b)<(3,'z') ORDER BY id", "3\n4\n5\n"),
    ("SELECT id FROM t WHERE c IS NULL", "4\n"),
    ("SELECT id FROM t WHERE c IS NOT NULL ORDER BY c DESC", "6\n5\n3\n2\n1\n"),
    ("SELECT count(*) FROM t WHERE id IS NULL", "0\n"),
    ("SELECT id FROM t WHERE 2=a ORDER BY id", "3\n4\n"),
    ("SELECT id FROM t WHERE 2<a ORDER BY id", "5\n"),
    ("SELECT id FROM t WHERE a+1=2 AND lower(b)='alpha'", "1\n"),
    ("SELECT id FROM t WHERE likelihood(a=2,0.01) ORDER BY id", "3\n4\n"),
    ("SELECT min(c),max(c),count(*),count(c),sum(c) FROM t", "10|60|6|5|170\n"),
    ("SELECT min(c) FROM t WHERE c>15", "20\n"),
    ("SELECT max(c) FROM t WHERE a=1", "20\n"),
    ("SELECT a,count(*),sum(c) FROM t GROUP BY a HAVING count(*)>1 ORDER BY a DESC", "2|2|30\n1|2|30\n"),
    ("SELECT DISTINCT a FROM t ORDER BY a NULLS LAST", "1\n2\n3\nNULL\n"),
    ("SELECT DISTINCT a,b FROM t ORDER BY a,b LIMIT 3 OFFSET 1", "1|Alpine\n1|alpha\n2|beta\n"),
    ("SELECT id FROM t ORDER BY a ASC,c DESC LIMIT 4", "6\n2\n1\n3\n"),
    ("SELECT id FROM t ORDER BY c DESC NULLS FIRST LIMIT 2", "4\n6\n"),
    ("SELECT id FROM t ORDER BY b COLLATE NOCASE DESC LIMIT 2 OFFSET 1", "4\n3\n"),
    ("SELECT t.id,r.b FROM t JOIN r ON t.a=r.a ORDER BY t.id", "1|one\n2|one\n3|two\n4|two\n"),
    ("SELECT t.id,r.b FROM t LEFT JOIN r ON t.a=r.a AND r.id>1 ORDER BY t.id", "1|NULL\n2|NULL\n3|two\n4|two\n5|NULL\n6|NULL\n"),
    ("SELECT t.id,r.b FROM t LEFT JOIN r ON t.a=r.a WHERE r.a IS NOT NULL ORDER BY t.id", "1|one\n2|one\n3|two\n4|two\n"),
    ("SELECT t.id,r.id FROM t RIGHT JOIN r ON t.a=r.a ORDER BY r.id,t.id", "1|1\n2|1\n3|2\n4|2\nNULL|3\n"),
    ("SELECT t.id,r.id FROM t FULL JOIN r ON t.a=r.a ORDER BY coalesce(t.id,99),r.id", "1|1\n2|1\n3|2\n4|2\n5|NULL\n6|NULL\nNULL|3\n"),
    ("SELECT t.id FROM t,r WHERE t.a=r.a AND r.a=2 ORDER BY t.id", "3\n4\n"),
    ("SELECT t.id FROM t CROSS JOIN r WHERE t.id=r.id ORDER BY t.id", "1\n2\n3\n"),
    ("SELECT id FROM (SELECT * FROM t WHERE c>15) WHERE a=1", "2\n"),
    ("SELECT a FROM (SELECT DISTINCT a FROM t) WHERE a>1 ORDER BY a", "2\n3\n"),
    ("SELECT a FROM (SELECT a,count(*) n FROM t GROUP BY a) WHERE n=2 ORDER BY a", "1\n2\n"),
    ("SELECT id FROM (SELECT id FROM t ORDER BY c DESC LIMIT 3) ORDER BY id", "3\n5\n6\n"),
    ("SELECT id FROM (SELECT id FROM t ORDER BY id LIMIT 4 OFFSET 1) WHERE id>2 ORDER BY id", "3\n4\n5\n"),
    ("SELECT a FROM t WHERE a IS NOT NULL UNION SELECT a FROM r ORDER BY a DESC LIMIT 3", "4\n3\n2\n"),
    ("SELECT a FROM t WHERE a IS NOT NULL INTERSECT SELECT a FROM r ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t WHERE a IS NOT NULL EXCEPT SELECT a FROM r ORDER BY a", "3\n"),
    ("SELECT a FROM (SELECT a FROM t UNION ALL SELECT a FROM r) WHERE a=2 ORDER BY a", "2\n2\n2\n"),
    ("SELECT a FROM (SELECT a FROM r UNION SELECT a FROM t) WHERE a>=2 ORDER BY a", "2\n3\n4\n"),
    ("SELECT a FROM r UNION ALL SELECT a FROM r ORDER BY a LIMIT 3 OFFSET 2", "2\n2\n4\n"),
    ("SELECT EXISTS(SELECT 1 FROM t WHERE a=3),EXISTS(SELECT 1 FROM t WHERE a=99)", "1|0\n"),
    ("SELECT id,(SELECT sum(c) FROM t s WHERE s.a=t.a) FROM t ORDER BY id", "1|30\n2|30\n3|30\n4|30\n5|50\n6|NULL\n"),
    ("WITH q AS MATERIALIZED (SELECT a,count(*) n FROM t GROUP BY a) SELECT a,n FROM q WHERE n=2 ORDER BY a", "1|2\n2|2\n"),
    ("WITH q AS NOT MATERIALIZED (SELECT * FROM t) SELECT x.id FROM q x JOIN q y ON x.id=y.id WHERE y.a=3", "5\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<5) SELECT sum(x) FROM q", "15\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION SELECT x+1 FROM q WHERE x<5) SELECT x FROM q ORDER BY x DESC LIMIT 2 OFFSET 1", "4\n3\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q ORDER BY 1 DESC LIMIT 4 OFFSET 1) SELECT x FROM q", "2\n3\n4\n5\n"),
    ("SELECT a,b FROM w WHERE a IN (1,3) ORDER BY a DESC,b DESC", "3|charlie\n1|alpha\n1|Alpine\n"),
    ("SELECT a,b FROM w WHERE c>=20 ORDER BY c", "1|Alpine\n2|beta\n3|charlie\n"),
    ("SELECT DISTINCT a FROM w ORDER BY a DESC", "3\n2\n1\n"),
    ("SELECT count(DISTINCT a),group_concat(DISTINCT a),sum(c) FILTER(WHERE a=1) FROM t", "3|1,2,3|30\n"),
    ("SELECT group_concat(b,';' ORDER BY id DESC) FROM t WHERE a=1", "Alpine;alpha\n"),
    ("SELECT 42 LIMIT 0", ""),
    ("SELECT id FROM t ORDER BY id LIMIT -1 OFFSET 4", "5\n6\n"),
]


@pytest.mark.parametrize("control", ["", ".testctrl optimizations 0xffffffff\n"])
@pytest.mark.parametrize("query,expected", CASES)
def test_planner_results(run_cli, control, query, expected):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=control + SETUP + query + ";\n")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", ("-All\n" if control else "") + expected)


@pytest.mark.parametrize("query,message", [
    ("SELECT * FROM t INDEXED BY missing", "no such index: missing"),
    ("SELECT * FROM t INDEXED BY tc WHERE c IS NULL", "no query solution"),
    ("SELECT * FROM t NATURAL JOIN r ON t.id=r.id", "a NATURAL join may not have an ON or USING clause"),
    ("SELECT * FROM t JOIN r USING(missing)", "cannot join using column missing - column not present in both tables"),
    ("SELECT * FROM t LEFT INNER JOIN r", "unknown join type: LEFT INNER"),
    ("SELECT 1 UNION SELECT 1,2", "SELECTs to the left and right of UNION do not have the same number of result columns"),
    ("VALUES(1),(2,3)", "all VALUES must have the same number of terms"),
    ("SELECT group_concat(DISTINCT b,';') FROM t", "DISTINCT aggregates must have exactly one argument"),
    ("SELECT missing.* FROM t", "no such table: missing"),
    ("SELECT *", "no tables specified"),
    ("SELECT * FROM t(1)", "'t' is not a function"),
    ("WITH q(x,y) AS (SELECT 1) SELECT * FROM q", "table q has 1 values for 2 columns"),
    ("WITH q AS (SELECT * FROM q) SELECT * FROM q", "circular reference: q"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT sum(x) FROM q) SELECT * FROM q", "recursive aggregate queries not supported"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT row_number() OVER () FROM q) SELECT * FROM q", "cannot use window functions in recursive queries"),
])
def test_select_planner_errors(run_cli, query, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP + query + ";")
    assert r.exit_code == 1
    assert message in r.stderr
