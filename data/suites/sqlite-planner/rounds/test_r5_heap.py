"""Compile planner statements under a hard heap limit set from the CLI."""
import pytest

from test_r3_memory import heap_extension


SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE TABLE s(a INTEGER,b INTEGER,c TEXT);
INSERT INTO s VALUES(2,20,'y'),(5,50,'v');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE INDEX tx ON t(a+b); CREATE INDEX tc ON t(c COLLATE NOCASE);
CREATE TABLE w(a,b,c,d,e,f,g,h,i,j);
INSERT INTO w VALUES(1,2,3,4,5,6,7,8,9,10);
CREATE INDEX wi ON w(a,b,c,d,e,f,g,h,i,j);
CREATE TABLE result(x);
"""


CASES = [
    ("INSERT INTO result SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 2)", "2|3\n"),
    ("INSERT INTO result SELECT q.a FROM t z,(SELECT t.a FROM t,u WHERE t.a=u.a) q,s WHERE s.a=q.a AND z.a=q.a", "1|2\n"),
    ("INSERT INTO result SELECT a FROM t NATURAL JOIN u NATURAL JOIN s", "1|2\n"),
    ("INSERT INTO result WITH q AS MATERIALIZED (SELECT a FROM t) SELECT x.a FROM q x,q y WHERE x.a=y.a", "3|6\n"),
    ("INSERT INTO result SELECT a FROM t UNION SELECT a FROM u ORDER BY a COLLATE NOCASE DESC", "4|10\n"),
    ("INSERT INTO result SELECT row_number() OVER (ORDER BY a) FROM t", "3|6\n"),
    ("INSERT INTO result SELECT sum(b) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM t", "3|140\n"),
    ("INSERT INTO result SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u WHERE u.a=t.a)", "1|2\n"),
    ("INSERT INTO result SELECT sum(a+b) FROM t GROUP BY a+b ORDER BY a+b", "3|66\n"),
    ("INSERT INTO result SELECT a FROM w WHERE a=1 AND b=2 AND c=3 AND d=4 AND e=5 AND f=6 AND g=7 AND h=8 AND i=9 AND j=10", "1|1\n"),
    ("INSERT INTO result SELECT t.a FROM t CROSS JOIN u ON t.a=u.a AND t.b=u.b CROSS JOIN s ON t.a=s.a AND t.b=s.b", "1|2\n"),
    ("INSERT INTO result SELECT a FROM t WHERE c LIKE 'x%' OR c LIKE 'y%'", "2|3\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
def test_heap_batch_queries_without_pressure(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin=SETUP+query+"; SELECT count(*),coalesce(sum(x),0) FROM result;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("budget", range(4096,32769,64))
def test_planner_compilation_at_fine_heap_boundaries(run_cli, heap_extension, query, expected, budget):
    sql = f".load {heap_extension}\n"+SETUP+f"SELECT heap_budget({budget});\n{query};\nSELECT hex(zeroblob(2000000));\n"
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=sql)
    # Both planner compilation and execution obey the limit. The final
    # allocation necessarily exceeds it, yielding a specified NOMEM error.
    assert result.exit_code == 1
    assert result.stdout == f"{budget}\n"
    assert "out of memory" in result.stderr
