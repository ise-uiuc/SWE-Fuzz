"""Fine heap budgets around planner and window-code allocations."""
import pytest

from test_r3_memory import heap_extension
from test_r6_resources import query_policy


SETUP = """
CREATE TABLE t(a INTEGER,b TEXT,c INTEGER);
INSERT INTO t VALUES(1,'x',10),(2,'y',20),(3,'z',30);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b); CREATE INDEX tc ON t(c);
CREATE INDEX tx ON t(abs(c));
CREATE TABLE u(a INTEGER,b TEXT,c INTEGER);
INSERT INTO u VALUES(2,'y',20),(4,'w',40);
CREATE INDEX ua ON u(a); CREATE INDEX ub ON u(b);
ANALYZE; UPDATE sqlite_stat1 SET stat='1000000 1'; ANALYZE sqlite_schema;
"""


CASES = [
    ("SELECT sum(q.a) FROM t CROSS JOIN (SELECT a FROM u UNION ALL SELECT a FROM t) q WHERE t.a=1", "12\n"),
    ("SELECT sum(a) FROM t WHERE a=2 OR a>2", "5\n"),
    ("SELECT sum(a) FROM t WHERE a=1 OR b='y' OR c=30", "6\n"),
    ("SELECT sum(abs(c)) FROM t INDEXED BY tx WHERE abs(c)>0", "60\n"),
    ("SELECT sum(a) FROM t WHERE a=2 AND b='y' AND c=20 AND abs(a)>0", "2\n"),
    ("SELECT sum(a) FROM (SELECT t.a FROM t LEFT JOIN u ON t.a=u.a AND (u.b='y' OR u.c=40))", "6\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("budget", list(range(16,16385,8))+[1048576])
def test_fine_heap_budgets_during_planning(run_cli, heap_extension, query, expected, budget):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
        f".bail on\n.load {heap_extension}\n"+SETUP+
        f"SELECT heap_budget({budget});\n{query};\n")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected)
    else:
        assert (result.exit_code, result.stdout) == (1, f"{budget}\n")
        assert "out of memory" in result.stderr


@pytest.mark.parametrize("function,expected", [("min", "40\n"), ("max", "80\n")])
@pytest.mark.parametrize("budget", list(range(0,16385,8))+[1048576])
def test_late_window_minmax_key_allocation_with_heap_budget(run_cli, query_policy, function, expected, budget):
    query = f"SELECT sum(x) FROM (SELECT {function}(c) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) x FROM t)"
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
        f".bail on\n.load {query_policy}\n"+SETUP+
        f"SELECT arm_policy(21,2,{budget});\n{query};\n")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected)
    else:
        assert (result.exit_code, result.stdout) == (1, f"{budget}\n")
        assert "out of memory" in result.stderr
