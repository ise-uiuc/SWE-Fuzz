import pytest

from test_r1_windows import BOUNDS, ROWS, SETUP, expected_frame


@pytest.mark.parametrize("kind", ["ROWS", "RANGE", "GROUPS"])
@pytest.mark.parametrize("start,end", BOUNDS)
@pytest.mark.parametrize("descending", [False, True])
def test_incremental_frames_without_exclusion(run_cli, kind, start, end, descending):
    sql = SETUP + f"SELECT id,sum(v) OVER w,count(*) OVER w FROM t WINDOW w AS (PARTITION BY p ORDER BY k {'DESC' if descending else 'ASC'} {kind} BETWEEN {start} AND {end}) ORDER BY id;"
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected_frame(kind,start,end,"NO OTHERS",descending))


@pytest.mark.parametrize("start,end", [("1 PRECEDING","1 FOLLOWING"), ("CURRENT ROW","2 FOLLOWING"), ("1 FOLLOWING","UNBOUNDED FOLLOWING"), ("UNBOUNDED PRECEDING","CURRENT ROW")])
@pytest.mark.parametrize("exclude", ["", " EXCLUDE TIES"])
def test_min_max_and_value_frames(run_cli, start, end, exclude):
    def bound(i, text):
        if text == "UNBOUNDED PRECEDING":
            return -100
        if text == "UNBOUNDED FOLLOWING":
            return 100
        if text == "CURRENT ROW":
            return i
        n,d = text.split()
        return i + int(n) * (-1 if d == "PRECEDING" else 1)

    expected = {}
    for partition in ("a", "b"):
        rows = [r for r in ROWS if r[1] == partition]
        for i,row in enumerate(rows):
            values = [r[3] for j,r in enumerate(rows) if bound(i,start)<=j<=bound(i,end)
                      and not (exclude and r[2]==row[2] and r[0]!=row[0])]
            vals = [min(values) if values else None,max(values) if values else None,
                    values[0] if values else None,values[-1] if values else None,
                    values[1] if len(values)>1 else None]
            expected[row[0]] = "|".join(str(v) if v is not None else "NULL" for v in [row[0]]+vals)
    sql = SETUP + f"SELECT id,min(v) OVER w,max(v) OVER w,first_value(v) OVER w,last_value(v) OVER w,nth_value(v,2) OVER w FROM t WINDOW w AS (PARTITION BY p ORDER BY k ROWS BETWEEN {start} AND {end}{exclude}) ORDER BY id;"
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","\n".join(expected[i] for i in sorted(expected))+"\n")


@pytest.mark.parametrize("order", ["ASC NULLS LAST", "DESC NULLS FIRST", "ASC NULLS FIRST", "DESC NULLS LAST"])
@pytest.mark.parametrize("frame", ["1 PRECEDING", "BETWEEN CURRENT ROW AND 1 FOLLOWING", "BETWEEN 1 PRECEDING AND 1 FOLLOWING"])
def test_range_frames_with_null_peers(run_cli, order, frame):
    setup = "CREATE TABLE t(id,k,v); INSERT INTO t VALUES(1,NULL,10),(2,1,20),(3,2,30),(4,NULL,40),(5,4,50);"
    expected = []
    for i,k,v in [(1,None,10),(2,1,20),(3,2,30),(4,None,40),(5,4,50)]:
        if k is None:
            total = 50
        else:
            direction = -1 if order.startswith("DESC") else 1
            lower = -1 if frame != "BETWEEN CURRENT ROW AND 1 FOLLOWING" else 0
            upper = 0 if frame == "1 PRECEDING" else 1
            total = sum(v2 for k2,v2 in [(1,20),(2,30),(4,50)] if lower<=(k2-k)*direction<=upper)
        expected.append(f"{i}|{total}")
    sql = setup + f"SELECT id,sum(v) OVER (ORDER BY k {order} RANGE {frame}) FROM t ORDER BY id;"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","\n".join(expected)+"\n")


CASES = [
    ("SELECT id,lead(v) OVER w,lag(v,2,99) OVER w,lead(v,0) OVER w FROM t WINDOW w AS (PARTITION BY p ORDER BY id) ORDER BY id", "1|3|99|2\n2|5|99|3\n3|7|2|5\n4|11|3|7\n5|NULL|5|11\n6|NULL|99|13\n"),
    ("SELECT id,(SELECT v+1),sum(v) OVER (PARTITION BY p ORDER BY id) FROM t ORDER BY id", "1|3|2\n2|4|5\n3|6|10\n4|8|17\n5|12|28\n6|14|13\n"),
    ("SELECT id,(SELECT max(s.v) FROM t s WHERE s.p=t.p),sum(v) OVER (PARTITION BY p) FROM t ORDER BY id", "1|11|28\n2|11|28\n3|11|28\n4|11|28\n5|11|28\n6|13|13\n"),
    ("SELECT p,sum(v),sum(sum(v)) OVER (ORDER BY p),row_number() OVER (ORDER BY sum(v)) FROM t GROUP BY p ORDER BY p", "a|28|28|2\nb|13|41|1\n"),
    ("SELECT id,s FROM (SELECT id,p,sum(v) OVER (PARTITION BY p ORDER BY id) s FROM t) WHERE p='a' AND id>3 ORDER BY id", "4|17\n5|28\n"),
    ("SELECT id,s FROM (SELECT id,p,sum(v) OVER () s FROM t) WHERE p='b'", "6|41\n"),
    ("SELECT id,s FROM (SELECT id,p,sum(v) OVER (PARTITION BY p) s,sum(v) OVER (PARTITION BY k) q FROM t) WHERE p='b'", "6|13\n"),
    ("SELECT id,s FROM (SELECT id,p,sum(v) OVER (PARTITION BY p) s FROM t UNION ALL SELECT 9,'b',99) WHERE p='b' ORDER BY id", "6|13\n9|99\n"),
    ("SELECT id,sum(v) OVER (ORDER BY p RANGE 1.5 PRECEDING) FROM t ORDER BY id", "1|28\n2|28\n3|28\n4|28\n5|28\n6|13\n"),
    ("SELECT id,sum(v) OVER (ORDER BY k RANGE BETWEEN 0.5 PRECEDING AND 0.5 FOLLOWING) FROM t ORDER BY id", "1|5\n2|5\n3|18\n4|18\n5|18\n6|18\n"),
    ("SELECT id,nth_value(v,1.0) OVER (ORDER BY id ROWS CURRENT ROW) FROM t ORDER BY id", "1|2\n2|3\n3|5\n4|7\n5|11\n6|13\n"),
    ("SELECT id,ntile(10) OVER (PARTITION BY p ORDER BY id) FROM t ORDER BY id", "1|1\n2|2\n3|3\n4|4\n5|5\n6|1\n"),
    ("SELECT id,sum(v) FILTER(WHERE v>3) OVER w,count(*) FILTER(WHERE v>3) OVER w FROM t WINDOW w AS (ORDER BY id ROWS 1 PRECEDING) ORDER BY id", "1|NULL|0\n2|NULL|0\n3|5|1\n4|12|2\n5|18|2\n6|24|2\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
def test_window_rewrite_and_builtins(run_cli, query, expected):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP + query + ";")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)
