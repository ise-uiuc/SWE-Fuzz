import pytest


SETUP = """
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,1,10,'a'),(2,1,20,'b'),(3,2,30,'c'),(4,2,NULL,'d'),(5,3,50,'e');
CREATE INDEX ti ON t(a,b);
CREATE INDEX td ON t(a DESC,b DESC);
CREATE INDEX tb ON t(b DESC);
CREATE INDEX tx ON t(b+0 DESC);
CREATE TABLE r(x INTEGER); INSERT INTO r VALUES(10),(30),(50),(NULL);
CREATE UNIQUE INDEX rx ON r(x DESC);
CREATE TABLE s(x INTEGER); INSERT INTO s VALUES(1),(2);
"""


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("query,expected", [
    ("SELECT id FROM t WHERE b IN (SELECT x FROM r) ORDER BY id", "1\n3\n5\n"),
    ("SELECT id FROM t INDEXED BY ti WHERE a IN (SELECT x FROM s) AND b IN (SELECT x FROM r) ORDER BY id", "1\n3\n"),
    ("SELECT min(b) FROM t INDEXED BY td WHERE a IN (1,2)", "10\n"),
    ("SELECT min(b+0) FROM t INDEXED BY tx", "10\n"),
    ("SELECT max(b+0) FROM t INDEXED BY tx", "50\n"),
    ("SELECT min(b) FROM t INDEXED BY tb WHERE b<40", "10\n"),
    ("SELECT DISTINCT b FROM t INDEXED BY tb ORDER BY b DESC NULLS FIRST", "NULL\n50\n30\n20\n10\n"),
    ("SELECT id FROM t INDEXED BY ti WHERE (a,b) IN (SELECT x,x*10 FROM s) ORDER BY a,b", "1\n"),
    ("SELECT id FROM t INDEXED BY ti WHERE (a,b) IN (SELECT x,x*10 FROM s) ORDER BY b,a LIMIT 1", "1\n"),
    ("SELECT DISTINCT a,b+0 FROM t INDEXED BY ti ORDER BY a,b+0", "1|10\n1|20\n2|NULL\n2|30\n3|50\n"),
    ("SELECT DISTINCT b+0,a FROM t INDEXED BY ti ORDER BY a,b+0", "10|1\n20|1\nNULL|2\n30|2\n50|3\n"),
    ("SELECT DISTINCT r.x FROM t,r WHERE t.b=r.x ORDER BY r.x", "10\n30\n50\n"),
    ("SELECT DISTINCT t.a,r.x FROM t,r WHERE t.b=r.x ORDER BY t.a,r.x", "1|10\n2|30\n3|50\n"),
    ("SELECT t.id,r.x FROM t,r WHERE t.c LIKE 'a%' AND t.b=r.x ORDER BY t.id", "1|10\n"),
    ("SELECT t.id,r.x FROM t,r WHERE t.c GLOB 'a*' AND t.b=r.x ORDER BY t.id", "1|10\n"),
    ("SELECT id FROM t WHERE (a=1 OR b=30) AND b>(SELECT min(x) FROM r) ORDER BY id", "2\n3\n"),
    ("SELECT id FROM t WHERE (a=1 OR b=30) AND a IN (SELECT x FROM s) ORDER BY id", "1\n2\n3\n"),
    ("SELECT id FROM t WHERE (a=1 OR b=30) AND length(c)>0 ORDER BY id", "1\n2\n3\n"),
    ("SELECT s.x,t.id FROM s LEFT JOIN t ON (t.a=s.x OR t.b=s.x*10) AND t.b>(SELECT min(x) FROM r) ORDER BY s.x,t.id", "1|2\n2|2\n2|3\n"),
    ("SELECT t.id FROM t WHERE EXISTS(SELECT 1 FROM r WHERE x=t.b OR x=t.a) ORDER BY t.id", "1\n3\n5\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT 1 FROM r WHERE x=10 OR x=30) ORDER BY id", "1\n2\n3\n4\n5\n"),
])
def test_descending_rhs_and_ordered_index_loops(run_cli, reverse, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=
                     SETUP+f"PRAGMA reverse_unordered_selects={int(reverse)};"+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("index", ["ti", "td"])
@pytest.mark.parametrize("ordering", ["a DESC,b DESC", "a,b DESC", "a DESC,b", "a,b"])
def test_reverse_skipscan_with_analyzed_duplicate_prefix(run_cli, index, ordering):
    sql = f"""
CREATE TABLE t(a INTEGER,b INTEGER);
WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<1000)
INSERT INTO t SELECT x%4,x FROM q;
CREATE INDEX ti ON t(a,b); CREATE INDEX td ON t(a DESC,b DESC);
ANALYZE;
SELECT a,b FROM t INDEXED BY {index} WHERE b BETWEEN 995 AND 1000 ORDER BY {ordering};
SELECT a FROM t WHERE EXISTS(SELECT 1 FROM t r WHERE r.b=1000) GROUP BY a ORDER BY a;
"""
    rows = [(b%4,b) for b in range(995,1001)]
    desc_a = ordering.startswith("a DESC")
    desc_b = ordering.endswith("b DESC")
    rows.sort(key=lambda row: (-row[0] if desc_a else row[0], -row[1] if desc_b else row[1]))
    expected = "".join(f"{a}|{b}\n" for a,b in rows)+"0\n1\n2\n3\n"
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("predicate", ["a=1 OR b=30", "b IN (10,30)"])
def test_deferred_index_seek_in_insert_and_update(run_cli, predicate):
    result = run_cli("-batch", ":memory:", stdin=SETUP+f"""
CREATE TABLE saved(c);
INSERT INTO saved SELECT c FROM t WHERE {predicate};
UPDATE t SET c=upper(c) WHERE {predicate};
SELECT c FROM saved ORDER BY c;
SELECT id,c FROM t ORDER BY id;
""")
    if predicate.startswith("a"):
        expected = "a\nb\nc\n1|A\n2|B\n3|C\n4|d\n5|e\n"
    else:
        expected = "a\nc\n1|A\n2|b\n3|C\n4|d\n5|e\n"
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)
