import pytest


@pytest.mark.parametrize("right_expression", ["l.id", "(SELECT l.id)", "(SELECT l.id FROM helper LIMIT 1)", "(SELECT max(id) FROM l)"])
@pytest.mark.parametrize("join", ["CROSS JOIN", "LEFT JOIN"])
def test_inner_index_lookup_key_containing_subquery(run_cli, right_expression, join):
    on = f"r.k={right_expression}"
    sql = f"""
CREATE TABLE l(id INTEGER PRIMARY KEY); INSERT INTO l VALUES(1),(2),(3);
CREATE TABLE middle(tag); INSERT INTO middle VALUES('x'),('y');
CREATE TABLE r(k INTEGER,v TEXT); INSERT INTO r VALUES(1,'a'),(3,'c');
CREATE INDEX rk ON r(k);
CREATE TABLE helper(n); INSERT INTO helper VALUES(1);
SELECT l.id,middle.tag,r.v FROM l CROSS JOIN middle {join} r INDEXED BY rk ON {on}
ORDER BY l.id,middle.tag;
"""
    if right_expression=="(SELECT max(id) FROM l)":
        expected = "1|x|c\n1|y|c\n2|x|c\n2|y|c\n3|x|c\n3|y|c\n"
    else:
        expected = "1|x|a\n1|y|a\n"+("2|x|NULL\n2|y|NULL\n" if join=="LEFT JOIN" else "")+"3|x|c\n3|y|c\n"
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("predicate,expected", [
    ("a IN (1,2) AND b IS NULL", "1\n2\n5\n"),
    ("a IN (1,2) AND b IS 5", "3\n4\n"),
    ("a IN (1,2) AND b IN (5,NULL)", "3\n4\n"),
])
@pytest.mark.parametrize("ordering", ["id", "id DESC"])
def test_in_scan_of_unique_index_with_is_constraints(run_cli, predicate, expected, ordering):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER);
INSERT INTO t VALUES(1,1,NULL),(2,1,NULL),(3,1,5),(4,2,5),(5,2,NULL);
CREATE UNIQUE INDEX ti ON t(a,b);
SELECT id FROM t INDEXED BY ti WHERE {predicate} ORDER BY {ordering};
""")
    if ordering.endswith("DESC"):
        expected = "\n".join(reversed(expected.splitlines()))+"\n"
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("query,expected", [
    ("SELECT id,(SELECT DISTINCT t.id FROM u) FROM t ORDER BY id", "1|1\n2|2\n3|3\n"),
    ("SELECT id,(SELECT DISTINCT t.a FROM u) FROM t ORDER BY id", "1|10\n2|20\n3|30\n"),
    ("SELECT (SELECT DISTINCT b FROM u WHERE b>0 LIMIT 1 OFFSET 1)", "20\n"),
    ("SELECT (SELECT DISTINCT b FROM u LIMIT 1 OFFSET 1)", "20\n"),
    ("SELECT DISTINCT b+0 FROM u ORDER BY b+0", "10\n20\n"),
    ("SELECT DISTINCT b COLLATE NOCASE FROM u ORDER BY b", "10\n20\n"),
])
def test_distinct_correlated_columns_and_scalar_offset(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(id INTEGER PRIMARY KEY,a); INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE TABLE u(b INTEGER NOT NULL); INSERT INTO u VALUES(10),(20);
CREATE UNIQUE INDEX ub ON u(b);
"""+query+";")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)
