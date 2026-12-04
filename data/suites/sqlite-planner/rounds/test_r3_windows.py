import pytest


SETUP = "CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20),(3,30);"


@pytest.mark.parametrize("query,expected", [
    ("SELECT sum(b),(SELECT sum(sum(b)) OVER ()) FROM t", "60|60\n"),
    ("SELECT a,sum(b),(SELECT sum(sum(b)) OVER ()) FROM t GROUP BY a ORDER BY a", "1|10|10\n2|20|20\n3|30|30\n"),
    ("SELECT a,sum(b),(SELECT sum(b) OVER (ORDER BY t.a)) FROM t GROUP BY a ORDER BY a", "1|10|10\n2|20|20\n3|30|30\n"),
    ("SELECT a,sum(b) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING) FROM t GROUP BY a ORDER BY a", "1|10\n2|30\n3|60\n"),
    ("SELECT sum(b) FILTER(WHERE a>1) OVER () FROM t ORDER BY sum(b) FILTER(WHERE a>2) OVER ()", "50\n50\n50\n"),
    ("SELECT sum(b) FILTER(WHERE a>1) OVER () FROM t ORDER BY sum(b) FILTER(WHERE a>1) OVER ()", "50\n50\n50\n"),
    ("SELECT sum(b) OVER () FROM t ORDER BY sum(b) FILTER(WHERE a>1) OVER ()", "60\n60\n60\n"),
    ("SELECT sum(b) FILTER(WHERE a>1) OVER () FROM t ORDER BY sum(b) OVER ()", "50\n50\n50\n"),
    ("SELECT sum(b) OVER (PARTITION BY a) FROM t ORDER BY sum(b) OVER ()", "10\n20\n30\n"),
    ("SELECT sum(b) OVER () FROM t ORDER BY sum(b) OVER (ORDER BY a)", "60\n60\n60\n"),
    ("SELECT sum(b) OVER (ORDER BY a) FROM t ORDER BY sum(b) OVER (ORDER BY a DESC) DESC", "10\n30\n60\n"),
    ("SELECT a,sum(b) OVER () FROM t GROUP BY a HAVING a>1 ORDER BY a", "2|50\n3|50\n"),
    ("SELECT a,sum(b) OVER (ORDER BY a) FROM t GROUP BY a HAVING sum(b)>10 ORDER BY a", "2|20\n3|50\n"),
    ("SELECT a,sum(b) OVER () FROM t GROUP BY a HAVING (SELECT a>1) ORDER BY a", "2|50\n3|50\n"),
    ("SELECT a,(SELECT sum(b) OVER ()) FROM t ORDER BY a", "1|10\n2|20\n3|30\n"),
    ("SELECT a,sum(b) OVER (ORDER BY a) FROM t UNION SELECT a,sum(b) OVER (ORDER BY a DESC) FROM t ORDER BY 1,2", "1|10\n1|60\n2|30\n2|50\n3|30\n3|60\n"),
    ("SELECT a,sum(b) OVER () FROM t INTERSECT SELECT a,60 FROM t ORDER BY 1", "1|60\n2|60\n3|60\n"),
    ("SELECT a,sum(b) OVER (PARTITION BY 1 ORDER BY 2 ROWS UNBOUNDED PRECEDING) FROM t ORDER BY a", "1|10\n2|30\n3|60\n"),
    ("SELECT a,sum(b) OVER (PARTITION BY 0+0 ORDER BY 1+1 RANGE UNBOUNDED PRECEDING) FROM t ORDER BY a", "1|60\n2|60\n3|60\n"),
])
@pytest.mark.parametrize("control", ["", "-WindowFunc", "-QueryFlattener"])
def test_window_comparison_and_outer_aggregate_scope(run_cli, query, expected, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = f"+All {control}\n" if control else ""
    r = run_cli("-batch", ":memory:", stdin=prefix+SETUP+query+";")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",output+expected)


@pytest.mark.parametrize("nth", ["1.0", "CAST(2 AS REAL)", "'2.0'", "3e0"])
def test_nth_value_numeric_integer_validation_in_excluded_frame(run_cli, nth):
    n = 1 if nth=="1.0" else 3 if nth=="3e0" else 2
    # EXCLUDE forces nth_value's step callback instead of its direct lookup.
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP+f"SELECT a,nth_value(b,{nth}) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING EXCLUDE NO OTHERS) FROM t ORDER BY a;")
    expected = "".join(f"{i}|{n*10 if i>=n else 'NULL'}\n" for i in range(1,4))
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)
