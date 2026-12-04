"""Planner boundary cases submitted as SQL to the sqlite3 shell."""
import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a); CREATE INDEX ub ON u(b);
"""


@pytest.mark.parametrize("query,expected", [
    # A compound anchor is sent to the recursive CTE's distinct FIFO or queue.
    ("WITH RECURSIVE q(x) AS (SELECT a FROM t UNION SELECT a FROM u UNION SELECT x+1 FROM q WHERE x<5) SELECT x FROM q ORDER BY x", "1\n2\n3\n4\n5\n"),
    ("WITH RECURSIVE q(x) AS (SELECT a FROM t UNION SELECT a FROM u UNION SELECT x+1 FROM q WHERE x<5 ORDER BY 1 DESC) SELECT x FROM q ORDER BY x", "1\n2\n3\n4\n5\n"),
    ("WITH RECURSIVE q(x) AS (SELECT a FROM t EXCEPT SELECT a FROM u UNION SELECT x+1 FROM q WHERE x<5 ORDER BY 1 DESC) SELECT x FROM q ORDER BY x", "1\n2\n3\n4\n5\n"),
    ("SELECT row_number() OVER (ORDER BY a),a FROM t UNION SELECT row_number() OVER (ORDER BY a),a FROM u UNION SELECT 0,0 ORDER BY 2,1", "0|0\n1|1\n1|2\n2|2\n3|3\n2|4\n"),
    ("SELECT DISTINCT q.x FROM t LEFT JOIN (SELECT a,a+10 AS x FROM u) q ON q.a=t.a ORDER BY q.x", "NULL\n12\n"),
    ("SELECT DISTINCT q.x FROM t LEFT JOIN (SELECT a,a+10 AS x FROM u) q ON q.a=t.a ORDER BY q.x DESC", "12\nNULL\n"),
    ("SELECT a FROM t WHERE (a IS NOT NULL AND b=20) OR (a=2 AND b=20) ORDER BY a", "2\n"),
    ("SELECT a FROM t WHERE a=2 OR 2>a ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t WHERE a BETWEEN 1 AND 2 OR b BETWEEN 20 AND 30 ORDER BY a", "1\n2\n3\n"),
    ("SELECT a FROM t WHERE (a,b) IN (SELECT min(a),b FROM u) ORDER BY a", "2\n"),
    ("SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u WHERE u.a=t.a OR u.b=t.b) ORDER BY a", "2\n"),
    ("SELECT count(*)+0 FROM t", "3\n"),
    ("SELECT DISTINCT t.a FROM (t FULL JOIN u USING(a)) ORDER BY t.a", "NULL\n1\n2\n3\n"),
    ("SELECT u.b FROM (t FULL JOIN u USING(a)) ORDER BY a", "NULL\n20\nNULL\n40\n"),
])
@pytest.mark.parametrize("control", ["", "-QueryFlattener", "-All"])
def test_compound_anchors_and_outer_join_expressions(run_cli, query, expected, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    banner = "" if not control else "-All\n" if control == "-All" else "+All -QueryFlattener\n"
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=prefix+SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banner+expected)


def test_table_reference_counter_limit_is_reported_by_shell(run_cli):
    # The source limits the number of simultaneous Table references to 65535.
    terms = ",".join("(SELECT a FROM t)" for _ in range(65535))
    result = run_cli("-batch", ":memory:", stdin=f"CREATE TABLE t(a); SELECT 1 WHERE 1 IN ({terms});")
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "", 'Parse error near line 1: too many references to "t": max 65535\n',
    )


def test_union_flattening_after_more_than_500_select_objects(run_cli):
    # Scalar subqueries increase nSelect without hitting the compound limit.
    predicates = ",".join("(SELECT 1)" for _ in range(501))
    result = run_cli("-batch", ":memory:", stdin=SETUP+f"""
SELECT q.a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q,t AS x
WHERE x.a=1 AND 1 IN ({predicates}) ORDER BY q.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n2\n2\n3\n4\n")
