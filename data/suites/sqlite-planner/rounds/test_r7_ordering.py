import pytest


@pytest.mark.parametrize("predicate,expected", [
    ("a=b OR b>a", "1\n2\n"),
    ("a=b OR b>=a", "1\n2\n"),
    ("a=b OR b<=a", "1\n3\n"),
])
def test_commuted_or_terms_retain_different_native_collations(run_cli, predicate, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a TEXT COLLATE NOCASE,b TEXT COLLATE BINARY);
INSERT INTO t VALUES('a','A'),('b','c'),('d','c');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
SELECT rowid FROM t WHERE {predicate} ORDER BY rowid;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_disjunction_of_two_table_comparisons_with_different_collations(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a TEXT COLLATE NOCASE); INSERT INTO t VALUES('a'),('b'),('d');
CREATE TABLE u(b TEXT COLLATE BINARY); INSERT INTO u VALUES('A'),('c'),('e');
CREATE INDEX ta ON t(a); CREATE INDEX ub ON u(b);
SELECT t.rowid,u.rowid FROM t CROSS JOIN u
WHERE t.a=u.b OR u.b>t.a ORDER BY t.rowid,u.rowid;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|1\n1|2\n1|3\n2|2\n2|3\n3|3\n",
    )


def test_equality_with_affinity_conversion_cannot_make_sort_key_constant(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(1),(2);
CREATE TABLE u(b TEXT); INSERT INTO u VALUES('1'),('01'),('2');
CREATE INDEX ub ON u(b);
SELECT t.a,u.b FROM t CROSS JOIN u WHERE t.a=u.b ORDER BY t.a,u.b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|01\n1|1\n2|2\n")


@pytest.mark.parametrize("join_column", [0,63,64,69])
@pytest.mark.parametrize("without_rowid", [False, True])
def test_automatic_index_with_keys_beyond_column_mask_width(run_cli, join_column, without_rowid):
    columns = ",".join(f"c{i} INTEGER" for i in range(72))
    values = ",".join(["1"]*70+["10","20"])
    second = ",".join(["2"]*70+["11","21"])
    suffix = " WITHOUT ROWID" if without_rowid else ""
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE outer_t(a INTEGER); INSERT INTO outer_t VALUES(1),(2),(3);
CREATE TABLE wide({columns},PRIMARY KEY(c70,c71)){suffix};
INSERT INTO wide VALUES({values}),({second});
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000' WHERE tbl='outer_t';
UPDATE sqlite_stat1 SET stat='1000 1 1' WHERE tbl='wide';
ANALYZE sqlite_schema;
SELECT x.a,y.c69,y.c70,y.c71 FROM outer_t x CROSS JOIN wide y
WHERE y.c{join_column}=x.a ORDER BY x.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|1|10|20\n2|2|11|21\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT DISTINCT abs(a),abs(a) FROM t ORDER BY abs(a),abs(a)", "1|1\n2|2\n3|3\n"),
    ("SELECT DISTINCT abs(q.a) FROM t LEFT JOIN (SELECT a FROM u) q ON q.a=t.a ORDER BY abs(q.a)", "NULL\n2\n"),
    ("SELECT a FROM t WHERE a IN (SELECT x.a FROM u x JOIN u y USING(a)) ORDER BY a", "2\n"),
    ("SELECT min(a+1) FROM t INDEXED BY tx", "2\n"),
    ("SELECT max(a+1) FROM t INDEXED BY tx", "4\n"),
    ("WITH RECURSIVE q(x) AS (SELECT a FROM t UNION ALL SELECT a FROM u UNION ALL SELECT x+1 FROM q WHERE x<3 ORDER BY 1) SELECT group_concat(x,',' ORDER BY x) FROM q", "1,2,2,2,3,3,3,3,4\n"),
    ("SELECT a FROM t UNION SELECT a FROM u UNION SELECT a+10 FROM t UNION SELECT a+20 FROM u ORDER BY 1", "1\n2\n3\n4\n11\n12\n13\n22\n24\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t ORDER BY a) SELECT a FROM q ORDER BY random()%1,a", "1\n2\n3\n"),
    ("SELECT 7 WHERE EXISTS(SELECT 1 FROM t WHERE a=1 OR a+1=3)", "7\n"),
    ("SELECT a FROM t WHERE (a=1 OR a+1=3) AND a=(SELECT 1) ORDER BY a", "1\n"),
])
def test_expression_ordering_and_merge_destinations(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="""
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(1),(2),(3);
CREATE INDEX ta ON t(a); CREATE INDEX tx ON t(a+1);
CREATE TABLE u(a INTEGER); INSERT INTO u VALUES(2),(4);
"""+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)
