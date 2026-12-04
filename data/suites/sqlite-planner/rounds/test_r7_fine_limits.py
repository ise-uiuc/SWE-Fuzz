import pytest

from test_r6_resources import query_policy
from test_r7_resources import SETUP, CASES


@pytest.mark.parametrize("query,expected", [CASES[0], CASES[17], CASES[18]])
@pytest.mark.parametrize("budget", range(0,16385,8))
def test_small_allocations_in_automatic_indexes_and_compound_selects(run_cli, query_policy, query, expected, budget):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                     f".bail on\n.load {query_policy}\n"+SETUP+
                     f"SELECT arm_policy(21,1,{budget});\n{query};\n")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected)
    else:
        assert result.exit_code == 1
        assert result.stdout == f"{budget}\n"
        assert "out of memory" in result.stderr


@pytest.mark.parametrize("query,expected", [
    ("SELECT row_number() OVER w FROM t WINDOW w AS (missing)", "1\n2\n"),
    ("CREATE VIEW v AS WITH q AS (SELECT a FROM t) SELECT a FROM q; WITH outer_q AS (SELECT 1) SELECT sum(a) FROM v", "3\n"),
])
def test_window_base_and_view_with_its_own_with_clause(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin=
                     "CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20);\n"+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("query,message", [
    ("SELECT sum(b) OVER (RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) FROM t", "RANGE with offset PRECEDING/FOLLOWING requires one ORDER BY expression"),
    ("SELECT row_number() OVER () FROM t ORDER BY sum(b)", "misuse of aggregate: sum()"),
])
def test_window_rewrite_reports_specific_aggregate_and_range_errors(run_cli, query, message):
    result = run_cli("-batch", ":memory:", stdin=
                     "CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20);\n"+query+";")
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "", f"Parse error near line 2: {message}\n",
    )
