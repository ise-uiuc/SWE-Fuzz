import pytest


@pytest.mark.parametrize("materialized", [False, True])
@pytest.mark.parametrize("query,expected", [
    ("SELECT a,b FROM q WHERE a=1 ORDER BY a,b", "1|10\n1|30\n"),
    ("SELECT a,b FROM q WHERE a=1 ORDER BY a,b+0", "1|10\n1|30\n"),
    ("SELECT a,b FROM q WHERE a=1 ORDER BY a,b,c", "1|10\n1|30\n"),
    ("SELECT a,count(*) FROM q GROUP BY a ORDER BY a", "1|2\n2|1\n"),
    ("SELECT a,b,count(*) FROM q GROUP BY a,b ORDER BY a,b", "1|10|1\n1|30|1\n2|20|1\n"),
    ("SELECT a,b FROM q ORDER BY a,b", "1|10\n1|30\n2|20\n"),
])
def test_subquery_order_matching_after_constant_prefix(run_cli, materialized, query, expected):
    inner = "SELECT a,b,c FROM t ORDER BY a,b,c LIMIT 100"
    if materialized:
        query = f"WITH q AS MATERIALIZED ({inner}) "+query
    else:
        query = query.replace("FROM q", f"FROM ({inner}) q")
    result = run_cli("-batch", ":memory:", stdin="CREATE TABLE t(a,b,c); INSERT INTO t VALUES(1,30,'z'),(2,20,'y'),(1,10,'x');"+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_unused_wide_subquery_columns_and_literal_nulls(run_cli):
    columns = ",".join(f"c{i}" for i in range(70))
    values = ",".join(str(i) for i in range(70))
    result = run_cli("-batch", ":memory:", stdin=f"""
.testctrl optimizations -QueryFlattener
CREATE TABLE t({columns}); INSERT INTO t VALUES({values});
SELECT c0 FROM (SELECT *,NULL AS unused FROM t LIMIT 3);
SELECT c0 FROM (SELECT *,NULL AS unused FROM t UNION ALL SELECT *,NULL AS unused FROM t);
CREATE INDEX low ON t(c0);
SELECT c0,c69 FROM t INDEXED BY low;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "+All -QueryFlattener\n0\n0\n0\n0|69\n")


def test_distinct_column_matching_in_unique_join_indexes(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER NOT NULL,b INTEGER NOT NULL,c INTEGER);
CREATE UNIQUE INDEX ti ON t(a,b);
INSERT INTO t VALUES(1,10,100),(2,20,200);
CREATE TABLE u(a INTEGER NOT NULL,b INTEGER NOT NULL,c INTEGER);
CREATE UNIQUE INDEX ui ON u(a,b);
INSERT INTO u VALUES(1,10,100),(2,20,200);
SELECT DISTINCT t.a+0,t.b,u.a,u.b FROM t CROSS JOIN u WHERE t.a=u.a AND t.b=u.b ORDER BY 1;
SELECT DISTINCT u.a,u.b,t.a,t.b FROM t CROSS JOIN u WHERE t.a=u.a AND t.b=u.b ORDER BY 1;
SELECT DISTINCT t.a COLLATE NOCASE,t.b,u.a,u.b FROM t CROSS JOIN u WHERE t.a=u.a AND t.b=u.b ORDER BY 1;
""")
    expected = "1|10|1|10\n2|20|2|20\n"*3
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)
