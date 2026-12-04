"""SQL-visible edges of SELECT rewriting and ordered index scans."""
import pytest


SETUP = """
CREATE TABLE t(a INTEGER PRIMARY KEY,b TEXT,c INTEGER);
INSERT INTO t VALUES(1,'x',10),(2,'y',20),(3,'z',30);
CREATE TABLE u(a INTEGER PRIMARY KEY,b TEXT,c INTEGER);
INSERT INTO u VALUES(2,'y',20),(4,'w',40);
CREATE TABLE wr(a INTEGER PRIMARY KEY,b INTEGER,c TEXT) WITHOUT ROWID;
INSERT INTO wr VALUES(1,30,'x'),(2,NULL,'y'),(3,10,'z');
CREATE INDEX ti ON t(b);
CREATE INDEX ui ON u(b);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT count(*)", "1\n"),
    ("SELECT count(*) FROM t,u", "6\n"),
    ("SELECT b FROM wr INDEXED BY sqlite_autoindex_wr_1 WHERE a=2 ORDER BY b NULLS LAST LIMIT 1", "NULL\n"),
    ("SELECT b FROM wr INDEXED BY sqlite_autoindex_wr_1 WHERE a IN (1,2,3) ORDER BY b NULLS LAST LIMIT 3", "10\n30\nNULL\n"),
    ("SELECT min(b) FROM wr WHERE a IN (1,2,3)", "10\n"),
    ("SELECT min(b) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM wr ORDER BY a", "30\n10\n10\n"),
    ("SELECT max(b) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM wr ORDER BY a", "30\n30\n10\n"),
    ("SELECT DISTINCT q.k,q.k FROM t LEFT JOIN (SELECT a,a+10 AS k FROM u) q ON q.a=t.a ORDER BY q.k,q.k", "NULL|NULL\n12|12\n"),
    ("SELECT count(*) FROM (SELECT a FROM t ORDER BY a) q", "3\n"),
    ("SELECT (SELECT count(*) FROM (SELECT a FROM u ORDER BY a) q WHERE q.a>t.a) FROM t ORDER BY a", "2\n1\n1\n"),
    ("SELECT a FROM t UNION ALL SELECT row_number() OVER (ORDER BY a) FROM u ORDER BY 1", "1\n1\n2\n2\n3\n"),
    ("SELECT a FROM t UNION SELECT row_number() OVER (ORDER BY a) FROM u ORDER BY 1", "1\n2\n3\n"),
    ("SELECT a FROM t UNION SELECT row_number() OVER (ORDER BY a) FROM u ORDER BY 1 COLLATE NOCASE", "1\n2\n3\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM u UNION SELECT a+10 FROM t UNION ALL SELECT a+20 FROM u ORDER BY 1", "1\n2\n3\n4\n11\n12\n13\n22\n24\n"),
    ("SELECT a FROM t UNION SELECT a FROM u UNION ALL SELECT a+10 FROM t UNION SELECT a+20 FROM u ORDER BY 1", "1\n2\n3\n4\n11\n12\n13\n22\n24\n"),
    ("SELECT DISTINCT a+1,a+1,a FROM t ORDER BY a+1,a+1,a", "2|2|1\n3|3|2\n4|4|3\n"),
    ("SELECT count(*) FROM (t JOIN u USING(a))", "1\n"),
    ("SELECT t.a FROM t LEFT JOIN u ON t.a=u.a LEFT JOIN wr ON u.a=wr.a ORDER BY t.a", "1\n2\n3\n"),
    ("SELECT DISTINCT t.a FROM t LEFT JOIN u ON t.a=u.a LEFT JOIN wr ON u.a=wr.a ORDER BY t.a DESC", "3\n2\n1\n"),
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a=u.a WHERE (u.a,u.c)=(SELECT 4,40) ORDER BY u.a", "NULL|4\n"),
    ("SELECT a FROM t WHERE (SELECT a,c)=(SELECT 2,20) ORDER BY a", "2\n"),
    ("SELECT a FROM t WHERE (a,c)=(SELECT 2,20) OR (a,c)=(SELECT 3,30) ORDER BY a", "2\n3\n"),
    ("SELECT a FROM t WHERE (a,c) IN (VALUES(2,20)) OR (a,c) IN (VALUES(3,30)) ORDER BY a", "2\n3\n"),
    ("SELECT count(*) FROM (SELECT a FROM t LIMIT 2) x JOIN (t x JOIN u z USING(a)) ON 1", "2\n"),
    ("SELECT count(*) FROM (SELECT a FROM t LIMIT 2) x JOIN (t y JOIN u x USING(a)) ON 1", "2\n"),
    ("SELECT t.a,q.c FROM t LEFT JOIN (SELECT a,c FROM u) q ON q.a=t.a ORDER BY t.a", "1|NULL\n2|20\n3|NULL\n"),
    ("SELECT t.a,q.c FROM t LEFT JOIN (SELECT a,c FROM (SELECT a,c FROM u)) q ON q.a=t.a ORDER BY t.a", "1|NULL\n2|20\n3|NULL\n"),
    ("SELECT (SELECT sum(q.a)) FROM (SELECT a FROM t) q", "6\n"),
    ("SELECT (SELECT (SELECT sum(q.a))) FROM (SELECT a FROM t) q", "6\n"),
])
def test_select_rewrite_boundaries(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("operation,expected", [
    ("UPDATE wr SET b=coalesce(b,0)+1", "1|31\n2|1\n3|11\n"),
    ("DELETE FROM wr WHERE b IS NOT 10", "3|10\n"),
])
def test_without_rowid_mutation_without_indexable_predicate(run_cli, operation, expected):
    result = run_cli("-batch", ":memory:", stdin=SETUP+operation+";\nSELECT a,b FROM wr ORDER BY a;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_ctas_names_integer_primary_key_selected_as_rowid(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP+"""
CREATE TABLE copied AS SELECT t.rowid,u.rowid FROM t JOIN u USING(a);
SELECT name,type FROM pragma_table_info('copied') ORDER BY cid;
SELECT * FROM copied;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "a|INT\na:1|INT\n2|2\n")


@pytest.mark.parametrize("direction,expected", [("", "1\n2\n3\n"), ("DESC", "3\n2\n1\n")])
def test_ordered_distinct_skips_large_duplicate_runs(run_cli, direction, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE d(a INTEGER,b INTEGER);
WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<120)
INSERT INTO d SELECT (x-1)/40+1,x FROM n;
CREATE INDEX di ON d(a,b); ANALYZE;
.testctrl optimizations -GroupByOrder
SELECT DISTINCT a FROM d INDEXED BY di ORDER BY a {direction};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "+All -GroupByOrder\n"+expected)
