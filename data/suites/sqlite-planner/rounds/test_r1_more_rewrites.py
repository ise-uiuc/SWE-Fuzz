import pytest

from test_r1_select_rewrites import SETUP


CASES = [
    ("SELECT 99,t.* FROM t WHERE id=2","99|2|1|Alpine|20\n"),
    ("SELECT *,'tail' FROM (x FULL JOIN y USING(k)) WHERE k=3","3|NULL|y3|tail\n"),
    ("SELECT t.*,r.* FROM t JOIN r USING(id) WHERE t.id=2","2|1|Alpine|20|2|2|two\n"),
    ("WITH q AS (SELECT 99) SELECT id FROM v WHERE id=1","1\n"),
    ("WITH r AS (SELECT 99 AS id) SELECT id FROM v WHERE id=1","1\n"),
    ("SELECT t.id,r.id FROM t RIGHT JOIN r ON t.a IS r.a WHERE t.id IS NOT NULL ORDER BY t.id","1|1\n2|1\n3|2\n4|2\n"),
    ("SELECT t.id,r.id FROM t FULL JOIN r ON t.a=r.a WHERE t.id IS NOT NULL ORDER BY t.id","1|1\n2|1\n3|2\n4|2\n5|NULL\n6|NULL\n"),
    ("SELECT t.id,r.id FROM t FULL JOIN r ON t.a=r.a WHERE r.id IS NOT NULL ORDER BY r.id,t.id","1|1\n2|1\n3|2\n4|2\nNULL|3\n"),
    ("SELECT id FROM t WHERE a=b ORDER BY id",""),
    ("SELECT id FROM t WHERE b=b COLLATE NOCASE ORDER BY id","1\n2\n3\n4\n5\n"),
    ("SELECT id FROM t WHERE id IS NULL OR a=3 ORDER BY id","5\n"),
    ("SELECT id FROM t WHERE a=1 OR 0 ORDER BY id","1\n2\n"),
    ("SELECT id FROM t WHERE (a=1 AND c=10) OR (a=1 AND c=20) ORDER BY id","1\n2\n"),
    ("SELECT id FROM t WHERE (c>15 AND a=1) OR (c>=20 AND a=2) ORDER BY id","2\n3\n"),
    ("SELECT id FROM t WHERE id BETWEEN 2 AND 4 ORDER BY id DESC","4\n3\n2\n"),
    ("SELECT a,count(*) FROM t GROUP BY 1 ORDER BY 1 NULLS LAST","1|2\n2|2\n3|1\nNULL|1\n"),
    ("SELECT x.k,q.n FROM x LEFT JOIN (SELECT id,1 AS n FROM t) q ON q.id=x.k GROUP BY 1 ORDER BY 1","1|1\n2|1\n"),
    ("SELECT id FROM t WHERE (id,a,c) IN (SELECT id,a,c FROM t ORDER BY 2,1,3) ORDER BY id","1\n2\n3\n5\n"),
    ("SELECT id FROM t INDEXED BY ta WHERE (id,a,c) IN (SELECT id,a,c FROM t GROUP BY 2,1,3 ORDER BY 3,2,1) ORDER BY id","1\n2\n3\n5\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 5) q ORDER BY a DESC","2\n2\n1\n1\nNULL\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 5) q ORDER BY a NULLS LAST","1\n1\n2\n2\nNULL\n"),
    ("SELECT a,b FROM (SELECT a,b FROM t ORDER BY a,b LIMIT 5) q ORDER BY a DESC,b ASC","2|beta\n2|bravo\n1|Alpine\n1|alpha\nNULL|NULL\n"),
    ("WITH q AS MATERIALIZED (SELECT a,b FROM t ORDER BY a,b LIMIT 5) SELECT a,b FROM q ORDER BY b,a","NULL|NULL\n1|Alpine\n1|alpha\n2|beta\n2|bravo\n"),
    ("SELECT id FROM (SELECT id FROM t UNION ALL SELECT id FROM r UNION ALL SELECT id FROM r) q WHERE id<3 ORDER BY id LIMIT 4 OFFSET 1","1\n1\n2\n2\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
def test_more_select_branches(run_cli, query, expected):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP + query + ";")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_unique_nullable_and_expression_indexes(run_cli):
    sql = """
CREATE TABLE u(a INTEGER NOT NULL,b TEXT NOT NULL,c INTEGER);
CREATE UNIQUE INDEX uab ON u(a,b);
CREATE UNIQUE INDEX uc ON u(c);
INSERT INTO u VALUES(1,'x',NULL),(2,'y',2),(3,'z',3);
SELECT DISTINCT a,b FROM u ORDER BY a;
SELECT DISTINCT b FROM u WHERE a=1;
SELECT DISTINCT c FROM u ORDER BY c;
SELECT c FROM u WHERE c IN (2,3) ORDER BY c;
SELECT c FROM u WHERE c IS 2;
SELECT count(*) FROM u WHERE a IS NULL;
CREATE INDEX expr ON u(a+1,length(b));
SELECT a+1,length(b) FROM u INDEXED BY expr ORDER BY 1;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|x\n2|y\n3|z\nx\nNULL\n2\n3\n2\n3\n2\n0\n2|1\n3|1\n4|1\n")


def test_duplicate_result_names_and_view_types(run_cli):
    sql = """
CREATE VIEW duplicate AS SELECT 1 AS x,2 AS x,3 AS 'x:1',4 AS x;
SELECT name FROM pragma_table_info('duplicate') ORDER BY cid;
SELECT * FROM duplicate;
CREATE TABLE saved AS SELECT CAST(1 AS INTEGER) AS a, CAST(2 AS TEXT) AS b;
SELECT name,type FROM pragma_table_info('saved') ORDER BY cid;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","x\nx:1\nx:2\nx:3\n1|2|3|4\na|INT\nb|TEXT\n")
