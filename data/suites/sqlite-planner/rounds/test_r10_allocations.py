"""Resource exhaustion while resolving and generating specific SELECT forms."""
import pytest

from test_r6_resources import query_policy
from test_r10_shapes import SETUP


@pytest.mark.parametrize("query,expected", [
    ("SELECT sum(a) FROM t WHERE EXISTS(SELECT 1 FROM u WHERE t.a=u.a) AND EXISTS(SELECT 1 FROM u WHERE t.b=u.b)", "2\n"),
    ("SELECT sum(n) FROM (SELECT count(DISTINCT b) AS n FROM t GROUP BY a)", "3\n"),
    ("SELECT sum(a) FROM t INDEXED BY ti WHERE (a,b,c) IN (SELECT a,b,c FROM u) AND b IN (10,20,30)", "2\n"),
    ("SELECT count(*) FROM (SELECT *,a+1 FROM (t NATURAL JOIN u))", "1\n"),
    ("SELECT count(*) FROM (SELECT t.*,u.* FROM t FULL JOIN u USING(a))", "4\n"),
    ("SELECT count(*) FROM (SELECT a,b FROM t UNION SELECT a,b FROM u ORDER BY 1)", "4\n"),
])
def test_select_allocation_boundaries(run_cli, query_policy, query, expected):
    # Keep the sweep in one item per query to limit pytest collection memory.
    for budget in list(range(0,16385,8))+[1048576]:
        result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                         f".bail on\n.load {query_policy}\n"+SETUP+
                         f"SELECT arm_policy(21,1,{budget});\n{query};\n")
        if result.exit_code == 0:
            assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected), budget
        else:
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, budget
