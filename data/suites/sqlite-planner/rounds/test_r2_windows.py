import pytest

from test_r1_windows import BOUNDS


SETUP = "CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20),(3,30);\n"


@pytest.mark.parametrize("second,values", [
    ("ORDER BY a GROUPS UNBOUNDED PRECEDING", [10,30,60]),
    ("ORDER BY a ROWS BETWEEN 1 PRECEDING AND CURRENT ROW", [10,30,50]),
    ("ORDER BY a ROWS BETWEEN 2 PRECEDING AND CURRENT ROW", [10,30,60]),
    ("ORDER BY a ROWS BETWEEN UNBOUNDED PRECEDING AND 1 FOLLOWING", [30,60,60]),
    ("ORDER BY a ROWS BETWEEN UNBOUNDED PRECEDING AND 2 FOLLOWING", [60,60,60]),
    ("ORDER BY a ROWS UNBOUNDED PRECEDING EXCLUDE CURRENT ROW", [None,10,30]),
    ("PARTITION BY a ORDER BY a ROWS UNBOUNDED PRECEDING", [10,20,30]),
    ("ORDER BY a DESC ROWS UNBOUNDED PRECEDING", [60,50,30]),
    ("ORDER BY b ROWS UNBOUNDED PRECEDING", [10,30,60]),
    ("ORDER BY a COLLATE NOCASE ROWS UNBOUNDED PRECEDING", [10,30,60]),
])
def test_different_window_definitions(run_cli, second, values):
    sql = SETUP + f"""
SELECT a,sum(b) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING),
 sum(b) OVER ({second}) FROM t ORDER BY a;
"""
    expected = "".join(f"{a}|{total}|{'NULL' if v is None else v}\n"
                       for a,total,v in zip([1,2,3],[10,30,60],values))
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("query,expected", [
    ("SELECT row_number() OVER () FROM t", "1\n2\n3\n"),
    ("SELECT sum(b) OVER (ROWS UNBOUNDED PRECEDING EXCLUDE GROUP) FROM t", "NULL\nNULL\nNULL\n"),
    ("SELECT sum(b) OVER (ROWS UNBOUNDED PRECEDING EXCLUDE TIES) FROM t", "10\n20\n30\n"),
    ("SELECT sum(b) OVER (ORDER BY a ROWS BETWEEN 0 FOLLOWING AND UNBOUNDED FOLLOWING) FROM t", "60\n50\n30\n"),
    ("SELECT sum(b) OVER (ORDER BY a ROWS BETWEEN 1-1 FOLLOWING AND UNBOUNDED FOLLOWING) FROM t", "60\n50\n30\n"),
    ("SELECT sum(b) OVER (ORDER BY a ROWS BETWEEN UNBOUNDED PRECEDING AND 0 PRECEDING) FROM t", "10\n30\n60\n"),
    ("SELECT sum(b) OVER (ORDER BY a ROWS BETWEEN UNBOUNDED PRECEDING AND 0+0 PRECEDING) FROM t", "10\n30\n60\n"),
    ("SELECT sum(b) FILTER(WHERE a<3) OVER (),sum(b) FILTER(WHERE a>1) OVER () FROM t", "30|50\n30|50\n30|50\n"),
    ("SELECT sum(sum(b)) OVER () FROM t GROUP BY a ORDER BY a", "60\n60\n60\n"),
    ("SELECT sum((SELECT max(u.b) FROM t u WHERE u.a<=t.a)) OVER (ORDER BY a) FROM t", "10\n30\n60\n"),
])
def test_window_rewrite_and_zero_offsets(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP + query + ";")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("start,end", BOUNDS)
@pytest.mark.parametrize("ordering", ["ASC NULLS LAST", "DESC NULLS FIRST"])
def test_range_offset_comparisons_with_reversed_null_order(run_cli, start, end, ordering):
    rows = [(1,None,10),(2,1,20),(3,2,30),(4,None,40),(5,4,50)]
    descending = ordering.startswith("DESC")
    nulls_first = "NULLS FIRST" in ordering
    ordered = sorted(rows, key=lambda r: (
        (0 if nulls_first else 1) if r[1] is None else (1 if nulls_first else 0),
        0 if r[1] is None else (-r[1] if descending else r[1]),r[0]))
    numbers = [(i,(-r[1] if descending else r[1])) for i,r in enumerate(ordered) if r[1] is not None]
    expected = {}
    for row_id,key,value in rows:
        peers = [i for i,r in enumerate(ordered) if r[1]==key]

        def boundary(bound, lower):
            if bound.startswith("UNBOUNDED"):
                return 0 if lower else len(ordered)-1
            if bound=="CURRENT ROW" or key is None:
                return min(peers) if lower else max(peers)
            amount,direction = bound.split()
            target = (-key if descending else key) + int(amount)*(-1 if direction=="PRECEDING" else 1)
            if lower:
                candidates = [i for i,k in numbers if k>=target]
                return min(candidates) if candidates else numbers[-1][0]+1
            candidates = [i for i,k in numbers if k<=target]
            return max(candidates) if candidates else numbers[0][0]-1

        left,right = boundary(start,True),boundary(end,False)
        frame = ordered[left:right+1] if left<=right else []
        expected[row_id] = f"{row_id}|{sum(r[2] for r in frame) if frame else 'NULL'}|{len(frame)}\n"
    sql = "CREATE TABLE t(id,k,v); INSERT INTO t VALUES(1,NULL,10),(2,1,20),(3,2,30),(4,NULL,40),(5,4,50);"
    sql += f"SELECT id,sum(v) OVER w,count(*) OVER w FROM t WINDOW w AS (ORDER BY k {ordering} RANGE BETWEEN {start} AND {end}) ORDER BY id;"
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","".join(expected[i] for i in sorted(expected)))


@pytest.mark.parametrize("other,expected", [
    ("2 PRECEDING AND 1 FOLLOWING", "30|30\n60|60\n50|60\n"),
    ("1 PRECEDING AND 2 FOLLOWING", "30|60\n60|60\n50|50\n"),
])
def test_windows_with_different_offset_expressions(run_cli, other, expected):
    sql = SETUP + f"SELECT sum(b) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING),sum(b) OVER (ORDER BY a ROWS BETWEEN {other}) FROM t ORDER BY a;"
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)
