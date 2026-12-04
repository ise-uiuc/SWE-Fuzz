"""SQL scripts for residual compound, CTE and virtual ordering paths."""
import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ti ON t(b,a);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE UNIQUE INDEX ui ON u(a);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM t INDEXED BY ti WHERE (a,b,c) IN (VALUES(1,10,'x'),(2,20,'y'),(3,30,'bad')) ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t INDEXED BY ti WHERE (a,b,c) IN (VALUES(1,10,'x'),(2,20,'y'),(3,30,'bad')) AND b IN (10,20) ORDER BY a", "1\n2\n"),
    ("WITH q AS NOT MATERIALIZED (SELECT a FROM t) SELECT x.a,y.a FROM q x JOIN q y USING(a) ORDER BY x.a", "1|1\n2|2\n3|3\n"),
    ("WITH q AS NOT MATERIALIZED (SELECT a FROM t UNION ALL SELECT a FROM u) SELECT x.a,y.a FROM q x JOIN q y USING(a) ORDER BY x.a", "1|1\n2|2\n2|2\n2|2\n2|2\n3|3\n4|4\n"),
    ("SELECT DISTINCT 7 FROM (t FULL JOIN u USING(a))", "7\n"),
    ("WITH q AS MATERIALIZED (SELECT 7 FROM (t FULL JOIN u USING(a))) SELECT DISTINCT * FROM q", "7\n"),
    ("SELECT DISTINCT value FROM generate_series(1,5) ORDER BY value+0", "1\n2\n3\n4\n5\n"),
    ("SELECT DISTINCT value FROM generate_series(1,5) ORDER BY value DESC", "5\n4\n3\n2\n1\n"),
    ("SELECT value FROM generate_series(1,5) GROUP BY value ORDER BY value DESC", "5\n4\n3\n2\n1\n"),
    ("SELECT DISTINCT rowid FROM generate_series(1,5) ORDER BY rowid", "1\n2\n3\n4\n5\n"),
    ("SELECT a FROM t UNION SELECT a FROM u UNION ALL SELECT a+10 FROM t UNION ALL SELECT a+20 FROM u ORDER BY 1 COLLATE BINARY", "1\n2\n3\n4\n11\n12\n13\n22\n24\n"),
    ("WITH q AS NOT MATERIALIZED (SELECT a FROM t UNION ALL SELECT a FROM u) SELECT a FROM t UNION SELECT a FROM q ORDER BY 1", "1\n2\n3\n4\n"),
    ("SELECT a,min(b) FILTER(WHERE a<0),max(b) FROM t", "3|NULL|30\n"),
    ("SELECT a,min(b) FILTER(WHERE a<0) FROM t GROUP BY a ORDER BY a", "1|NULL\n2|NULL\n3|NULL\n"),
    ("SELECT DISTINCT q.a+1,q.a+1 FROM t LEFT JOIN (SELECT a FROM u) q ON q.a=t.a ORDER BY 1,2", "NULL|NULL\n3|3\n"),
])
def test_residual_select_shapes(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("trusted", [0, 1])
def test_view_uses_innocuous_table_function(run_cli, trusted):
    result = run_cli("-batch", ":memory:", stdin=f"""
PRAGMA trusted_schema={trusted};
CREATE VIEW series_view AS SELECT value FROM generate_series(2,4);
SELECT * FROM series_view ORDER BY value;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n3\n4\n")


def test_recursive_cte_schema_qualified_name_resolves_real_table(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE q(x); INSERT INTO q VALUES(2),(3);
WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x FROM main.q)
SELECT x FROM q ORDER BY x;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n2\n3\n")
