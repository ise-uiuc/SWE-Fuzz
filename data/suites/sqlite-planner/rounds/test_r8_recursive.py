"""Recursive cursor remapping and nonliteral compound-select limits."""
import pytest


@pytest.mark.parametrize("control", ["", "-All"])
@pytest.mark.parametrize("query,expected", [
    ("WITH RECURSIVE r(x) AS (VALUES(1) UNION ALL SELECT r.x+u.a FROM u CROSS JOIN r WHERE r.x<2 AND u.a=2) SELECT x FROM r ORDER BY x", "1\n3\n"),
    ("SELECT q.a,r.x FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q CROSS JOIN (WITH RECURSIVE r(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM r WHERE x<2 UNION ALL SELECT x+2 FROM r WHERE x<2) SELECT x FROM r) r ORDER BY q.a,r.x", "1|1\n1|2\n1|3\n2|1\n2|1\n2|2\n2|2\n2|3\n2|3\n4|1\n4|2\n4|3\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM u LIMIT abs(3)", "1\n2\n2\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM u LIMIT -1", "1\n2\n2\n4\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM u LIMIT 0", ""),
])
def test_recursive_tables_and_compound_limit_forms(run_cli, control, query, expected):
    prefix = ".testctrl optimizations -All\n" if control else ""
    result = run_cli("-batch", ":memory:", stdin=prefix+"""
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2);
CREATE TABLE u(a); INSERT INTO u VALUES(2),(4);
"""+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", ("-All\n" if control else "")+expected,
    )


def test_join_selectivity_for_equality_to_small_negative_integer(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(-2),(2);
CREATE TABLE u(a INTEGER); INSERT INTO u VALUES(2),(4);
SELECT t.a,u.a FROM t CROSS JOIN u WHERE t.a=-2 ORDER BY t.a,u.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "-2|2\n-2|4\n")
