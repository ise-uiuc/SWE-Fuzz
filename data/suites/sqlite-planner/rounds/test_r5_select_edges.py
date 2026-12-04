import pytest

from test_r5_rewrites import SETUP


@pytest.mark.parametrize("query,expected", [
    ("SELECT DISTINCT 1", "1\n"),
    ("SELECT DISTINCT 1 WHERE coalesce(1,0)=1", "1\n"),
    ("SELECT DISTINCT 1 UNION ALL SELECT DISTINCT 2", "1\n2\n"),
    ("SELECT t.a,u.a,s.a FROM t JOIN u ON coalesce(0,0)=1 RIGHT JOIN s ON s.a=u.a ORDER BY s.a", "NULL|NULL|2\nNULL|NULL|5\n"),
    ("SELECT t.a,u.a FROM t FULL JOIN u ON t.a IS u.a ORDER BY coalesce(t.a,u.a)", "1|NULL\n2|2\n3|NULL\nNULL|4\n"),
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a IS u.a ORDER BY u.a", "2|2\nNULL|4\n"),
    ("SELECT t.a FROM t WHERE t.a IS t.b", ""),
    ("SELECT q.a,g.value FROM (SELECT a FROM t) q JOIN generate_series(q.a,q.a) g ORDER BY q.a", "1|1\n2|2\n3|3\n"),
    ("SELECT q.a,(SELECT value FROM generate_series(q.a,q.a)) FROM (SELECT a FROM t) q ORDER BY q.a", "1|1\n2|2\n3|3\n"),
    ("SELECT t.a FROM t WHERE t.a IN (SELECT value FROM generate_series(t.a,t.a)) ORDER BY t.a", "1\n2\n3\n"),
    ("SELECT count(*) FROM t HAVING count(*)>0", "3\n"),
    ("SELECT count(*)+0 FROM t HAVING count(*)>0", "3\n"),
    ("SELECT count(*) FROM t HAVING max(a)>0", "3\n"),
    ("SELECT count(DISTINCT a) FROM t", "3\n"),
    ("SELECT count(*) OVER (),count(*) FROM t", "1|3\n"),
    ("SELECT t.a,(SELECT count(*) FROM (SELECT u.a WHERE u.a=t.a UNION ALL SELECT u.a)) FROM t,u WHERE u.a=2 ORDER BY t.a", "1|1\n2|2\n3|1\n"),
    ("SELECT count(*) FROM (SELECT a FROM t UNION SELECT a FROM u)", "4\n"),
    ("SELECT a,json_group_array((SELECT u.b FROM u WHERE u.a=t.a)) OVER (ORDER BY a ROWS 1 PRECEDING) FROM t ORDER BY a", "1|[null]\n2|[null,200]\n3|[200,null]\n"),
    ("SELECT a,json_group_array((SELECT u.b FROM u WHERE u.a=t.a)) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND 1 FOLLOWING) FROM t ORDER BY a", "1|[null,200]\n2|[200,null]\n3|[null]\n"),
    ("SELECT a,last_value(b) OVER (ORDER BY a ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING) FROM t ORDER BY a", "1|30\n2|30\n3|NULL\n"),
    ("SELECT a,last_value(b) OVER (ORDER BY a ROWS BETWEEN 2 PRECEDING AND 1 PRECEDING) FROM t ORDER BY a", "1|NULL\n2|10\n3|20\n"),
])
def test_select_and_window_boundary_expressions(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_cte_name_does_not_shadow_update_from_target(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP+"""
WITH t(a,b) AS (VALUES(99,999))
UPDATE t SET b=q.b FROM u q WHERE q.a=t.a;
SELECT a,b FROM t ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|10\n2|200\n3|30\n")


def test_table_reference_counter_limit_is_a_sql_error(run_cli):
    # Each independent scalar SELECT uses 64 tables, below the join limit.
    # Expanding the 1024th one exceeds the table's 16-bit reference counter.
    subquery = "(SELECT 1 FROM "+",".join("t" for _ in range(64))+")"
    sql = "CREATE TABLE t(a); SELECT "+",".join(subquery for _ in range(1024))+";"
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert 'too many references to "t": max 65535' in result.stderr


def test_having_requires_an_aggregate_in_the_select(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP+"SELECT 1 FROM t HAVING count(*)>0;")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "HAVING clause on a non-aggregate query" in result.stderr
