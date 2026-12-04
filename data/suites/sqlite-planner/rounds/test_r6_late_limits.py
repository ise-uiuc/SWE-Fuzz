import pytest

from test_r3_memory import heap_extension
from test_r6_resources import query_policy, SETUP


CASES = [
    ("SELECT sum(value) FROM generate_series(1,4) WHERE value IN (1,3)", "4\n"),
    ("SELECT sum(value) FROM generate_series(1,4) WHERE (value,start)=(3,1) LIMIT 1 OFFSET 0", "3\n"),
    ("SELECT sum(t.a) FROM t LEFT JOIN u ON t.a=u.a RIGHT JOIN t AS r ON u.a=r.a", "2\n"),
    ("SELECT count(*) FROM t WHERE (a,b) IN (SELECT a,b FROM u ORDER BY b)", "1\n"),
    ("SELECT sum(a) FROM t WHERE c LIKE 'x%' OR c GLOB 'y*'", "3\n"),
    ("SELECT sum(a) FROM t WHERE a=1 OR a>2", "4\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION SELECT x+1 FROM q WHERE x<3 ORDER BY 1 DESC) SELECT sum(x) FROM q", "6\n"),
    ("SELECT count(DISTINCT a) FILTER(WHERE b>1) FROM t", "3\n"),
    ("SELECT max(b),sum(a) FROM t", "30|6\n"),
    ("SELECT count(*),sum(a) FROM (SELECT a,b FROM t UNION SELECT a,b FROM u ORDER BY 1)", "4|10\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("event,ordinal", [(21,1),(21,2),(20,1),(20,2)])
@pytest.mark.parametrize("budget", list(range(0,16385,64))+[1048576])
def test_late_planner_resource_limit(run_cli, query_policy, query, expected, event, ordinal, budget):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                     f".bail on\n.load {query_policy}\n"+SETUP+
                     f"SELECT arm_policy({event},{ordinal},{budget});\n{query};\n")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected)
    else:
        assert result.exit_code == 1
        assert result.stdout == f"{budget}\n"
        assert "out of memory" in result.stderr


@pytest.mark.parametrize("query,expected", [
    ("SELECT sum(a) FILTER(WHERE a>1) FROM t", "5\n"),
    ("SELECT sum(x) FROM (SELECT row_number() OVER () x FROM t)", "6\n"),
    ("SELECT sum(x) FROM (SELECT sum(b) OVER w x FROM t WINDOW w AS (ORDER BY a ROWS 1 PRECEDING))", "90\n"),
    ("SELECT sum(x) FROM (SELECT row_number() OVER w x FROM t WINDOW base AS (ORDER BY a),w AS (base ROWS 1 PRECEDING))", "6\n"),
    ("WITH q AS (SELECT a FROM t) SELECT sum(a) FROM q", "6\n"),
])
@pytest.mark.parametrize("budget", list(range(16,8193,16))+[1048576])
def test_parser_window_and_with_objects_at_small_heap_limits(run_cli, heap_extension, query, expected, budget):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                     f".bail on\n.load {heap_extension}\n"+SETUP+
                     f"SELECT heap_budget({budget});\n{query};\n")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected)
    else:
        assert result.exit_code == 1
        assert result.stdout == f"{budget}\n"
        assert "out of memory" in result.stderr
