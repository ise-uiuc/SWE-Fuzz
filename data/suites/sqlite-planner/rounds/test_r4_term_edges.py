import pytest


@pytest.mark.parametrize("condition,expected", [
    ("likelihood(a>1,0.01)", "2\n3\n"),
    ("likelihood(a<3,0.99)", "1\n2\n"),
    ("likelihood(a BETWEEN 1 AND 2,0.1)", "1\n2\n"),
    ("likelihood(a IS NOT NULL,0.02)", "1\n2\n3\n"),
    ("likely(a>=2) AND unlikely(a<=3)", "2\n3\n"),
    ("rowid=a AND a=b AND b=2", "2\n"),
    ("a=b AND b=c AND rowid=c AND c=2", "2\n"),
    ("(a>1 OR b<3) AND c=(SELECT 2)", "2\n"),
    ("(a>1 OR b<3) AND a=(SELECT max(a) FROM t)", "3\n"),
    ("(a<2 OR b>2) AND b=c AND c IN (1,3)", "1\n3\n"),
])
@pytest.mark.parametrize("control", ["", "-PropagateConst", "-Transitive"])
def test_range_probabilities_and_transitive_rowid_constraints(run_cli, condition, expected, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = f"+All {control}\n" if control else ""
    result = run_cli("-batch", ":memory:", stdin=prefix+f"""
CREATE TABLE t(a INTEGER,b INTEGER,c INTEGER);
INSERT INTO t VALUES(1,1,1),(2,2,2),(3,3,3);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b); CREATE INDEX tc ON t(c);
SELECT DISTINCT rowid FROM t WHERE {condition} ORDER BY rowid;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",output+expected)


@pytest.mark.parametrize("left_affinity,right_affinity", [("TEXT","INTEGER"),("BLOB","INTEGER"),("INTEGER","TEXT"),("TEXT","REAL")])
@pytest.mark.parametrize("vector", [False,True])
def test_in_subquery_affinities_that_prevent_index_comparison(run_cli, left_affinity, right_affinity, vector):
    condition = "(a,b) IN (SELECT x,y FROM rhs)" if vector else "a IN (SELECT x FROM rhs)"
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(id INTEGER PRIMARY KEY,a {left_affinity},b TEXT);
INSERT INTO t VALUES(1,'1','x'),(2,'2','y'),(3,'3','z');
CREATE INDEX ti ON t(a,b);
CREATE TABLE rhs(x {right_affinity},y TEXT); INSERT INTO rhs VALUES(2,'y');
SELECT id FROM t INDEXED BY ti WHERE {condition} ORDER BY id;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","2\n")


def test_bloom_filter_on_implicit_rowid(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE outer_t(k); INSERT INTO outer_t VALUES(1),(2),(3),(999);
CREATE TABLE inner_t(v); INSERT INTO inner_t VALUES('a'),('b'),('c');
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='outer_t';
UPDATE sqlite_stat1 SET stat='20000000' WHERE tbl='inner_t'; ANALYZE sqlite_schema;
.eqp on
SELECT outer_t.k,inner_t.v FROM outer_t CROSS JOIN inner_t
WHERE inner_t.rowid=outer_t.k AND inner_t.v!='b' ORDER BY outer_t.k;
""")
    assert result.exit_code == 0
    assert result.stderr == ""
    assert "BLOOM FILTER ON inner_t (rowid=?)" in result.stdout
    assert result.stdout.endswith("1|a\n3|c\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT count(*) FILTER(WHERE a>1) FROM v", "5\n"),
    ("SELECT count(a) FROM v", "6\n"),
    ("SELECT count(*) FROM v HAVING count(*)>0", "6\n"),
    ("SELECT count(*) FROM v ORDER BY 1", "6\n"),
    ("SELECT count(*) OVER () FROM v ORDER BY a", "6\n6\n6\n6\n6\n6\n"),
    ("SELECT 7+count(*) FROM v", "13\n"),
    ("SELECT t.a,(SELECT count(*) FROM (SELECT a FROM t UNION ALL SELECT a FROM u) WHERE a=t.a) FROM t ORDER BY t.a", "1|1\n2|2\n3|1\n"),
    ("WITH q AS (SELECT a FROM t UNION ALL SELECT a FROM u) SELECT count(*) FROM q", "6\n"),
])
def test_count_of_compound_view_rewrite_guards(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2),(3);
CREATE TABLE u(a); INSERT INTO u VALUES(2),(4),(5);
CREATE VIEW v AS SELECT a FROM t UNION ALL SELECT a FROM u;
"""+query+";")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)
