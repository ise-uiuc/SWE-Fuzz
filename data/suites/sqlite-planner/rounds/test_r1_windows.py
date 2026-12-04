import pytest


ROWS = [(1, "a", 1, 2), (2, "a", 1, 3), (3, "a", 2, 5),
        (4, "a", 4, 7), (5, "a", 4, 11), (6, "b", 2, 13)]
SETUP = "CREATE TABLE t(id INTEGER PRIMARY KEY,p,k,v); INSERT INTO t VALUES " + ",".join(
    f"({i},'{p}',{k},{v})" for i, p, k, v in ROWS) + ";\n"
BOUNDS = [
    ("UNBOUNDED PRECEDING", "CURRENT ROW"),
    ("UNBOUNDED PRECEDING", "UNBOUNDED FOLLOWING"),
    ("UNBOUNDED PRECEDING", "1 PRECEDING"),
    ("UNBOUNDED PRECEDING", "2 FOLLOWING"),
    ("2 PRECEDING", "1 PRECEDING"),
    ("2 PRECEDING", "CURRENT ROW"),
    ("1 PRECEDING", "2 FOLLOWING"),
    ("1 PRECEDING", "UNBOUNDED FOLLOWING"),
    ("CURRENT ROW", "CURRENT ROW"),
    ("CURRENT ROW", "2 FOLLOWING"),
    ("CURRENT ROW", "UNBOUNDED FOLLOWING"),
    ("1 FOLLOWING", "2 FOLLOWING"),
    ("2 FOLLOWING", "1 FOLLOWING"),
    ("2 PRECEDING", "3 PRECEDING"),
    ("1 FOLLOWING", "UNBOUNDED FOLLOWING"),
]


def expected_frame(kind, start, end, exclude, descending):
    result = {}
    for partition in ("a", "b"):
        rows = sorted([r for r in ROWS if r[1] == partition],
                      key=lambda r: (-r[2] if descending else r[2], r[0]))
        keys = sorted({r[2] for r in rows}, reverse=descending)
        for i, row in enumerate(rows):
            pos = i if kind == "ROWS" else keys.index(row[2])
            if kind == "RANGE":
                pos = -row[2] if descending else row[2]

            def boundary(bound):
                if bound.startswith("UNBOUNDED"):
                    return -float("inf") if "PRECEDING" in bound else float("inf")
                if bound == "CURRENT ROW":
                    return pos
                n, direction = bound.split()
                return pos + int(n) * (-1 if direction == "PRECEDING" else 1)

            values = []
            for j, candidate in enumerate(rows):
                cpos = j if kind == "ROWS" else keys.index(candidate[2])
                if kind == "RANGE":
                    cpos = -candidate[2] if descending else candidate[2]
                if not boundary(start) <= cpos <= boundary(end):
                    continue
                if exclude == "CURRENT ROW" and candidate[0] == row[0]:
                    continue
                if exclude == "GROUP" and candidate[2] == row[2]:
                    continue
                if exclude == "TIES" and candidate[2] == row[2] and candidate[0] != row[0]:
                    continue
                values.append(candidate[3])
            result[row[0]] = f"{row[0]}|{sum(values) if values else 'NULL'}|{len(values)}"
    return "\n".join(result[i] for i in sorted(result)) + "\n"


@pytest.mark.parametrize("kind", ["ROWS", "RANGE", "GROUPS"])
@pytest.mark.parametrize("start,end", BOUNDS)
@pytest.mark.parametrize("exclude", ["NO OTHERS", "CURRENT ROW", "GROUP", "TIES"])
@pytest.mark.parametrize("descending", [False, True])
def test_window_frame_matrix(run_cli, kind, start, end, exclude, descending):
    frame = f"PARTITION BY p ORDER BY k {'DESC' if descending else 'ASC'} {kind} BETWEEN {start} AND {end} EXCLUDE {exclude}"
    sql = SETUP + f"SELECT id,sum(v) OVER w,count(*) OVER w FROM t WINDOW w AS ({frame}) ORDER BY id;"
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected_frame(kind, start, end, exclude, descending))


@pytest.mark.parametrize("control", ["", ".testctrl optimizations 0xffffffff\n"])
def test_window_builtin_functions_and_chaining(run_cli, control):
    sql = control + SETUP + """
SELECT id,row_number() OVER w,rank() OVER w,dense_rank() OVER w,
 printf('%.2f',percent_rank() OVER w),printf('%.2f',cume_dist() OVER w),
 ntile(3) OVER w,lag(v) OVER w,lead(v,2,99) OVER w,
 first_value(v) OVER f,last_value(v) OVER f,nth_value(v,2) OVER f
FROM t WINDOW w AS (PARTITION BY p ORDER BY k),
 f AS (w ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) ORDER BY id;
SELECT id, sum(v) FILTER(WHERE v%2=1) OVER (PARTITION BY p ORDER BY k),
 sum(v) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING),
 sum(v) OVER (PARTITION BY k ORDER BY id ROWS UNBOUNDED PRECEDING) FROM t ORDER BY id;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert r.stdout == ("-All\n" if control else "") + (
        "1|1|1|1|0.00|0.40|1|NULL|5|2|3|3\n"
        "2|2|1|1|0.00|0.40|1|2|7|2|5|3\n"
        "3|3|3|2|0.50|0.60|2|3|11|3|7|5\n"
        "4|4|4|3|0.75|1.00|2|5|99|5|11|7\n"
        "5|5|4|3|0.75|1.00|3|7|99|7|11|11\n"
        "6|1|1|1|0.00|1.00|1|NULL|99|13|13|NULL\n"
        "1|3|2|2\n2|3|5|5\n3|8|10|5\n4|26|17|7\n5|26|28|18\n6|13|41|18\n"
    )


@pytest.mark.parametrize("expr,message", [
    ("sum(v) OVER missing", "no such window: missing"),
    ("sum(DISTINCT v) OVER ()", "DISTINCT is not supported for window functions"),
    ("abs(v) OVER ()", "abs() may not be used as a window function"),
    ("rank() FILTER (WHERE v>0) OVER ()", "FILTER clause may only be used with aggregate window functions"),
    ("sum(v) OVER (ROWS BETWEEN CURRENT ROW AND 1 PRECEDING)", "unsupported frame specification"),
    ("sum(v) OVER (ROWS BETWEEN 1 FOLLOWING AND CURRENT ROW)", "unsupported frame specification"),
    ("sum(v) OVER (ORDER BY k,v RANGE 1 PRECEDING)", "RANGE with offset PRECEDING/FOLLOWING requires one ORDER BY expression"),
    ("sum(v) OVER (ROWS -1 PRECEDING)", "frame starting offset must be a non-negative integer"),
    ("sum(v) OVER (ROWS 1.5 PRECEDING)", "frame starting offset must be a non-negative integer"),
    ("sum(v) OVER (ROWS v PRECEDING)", "frame starting offset must be a non-negative integer"),
    ("sum(v) OVER (ROWS BETWEEN CURRENT ROW AND NULL FOLLOWING)", "frame ending offset must be a non-negative integer"),
    ("sum(v) OVER (ORDER BY k RANGE 'bad' PRECEDING)", "frame starting offset must be a non-negative number"),
    ("sum(v) OVER (ORDER BY k RANGE BETWEEN CURRENT ROW AND -1 FOLLOWING)", "frame ending offset must be a non-negative number"),
    ("nth_value(v,0) OVER ()", "second argument to nth_value must be a positive integer"),
    ("ntile(0) OVER ()", "argument of ntile must be a positive integer"),
])
def test_window_errors(run_cli, expr, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP + f"SELECT {expr} FROM t;")
    assert r.exit_code == 1
    assert message in r.stderr


@pytest.mark.parametrize("definition,message", [
    ("w AS (PARTITION BY p), w2 AS (w PARTITION BY k)", "cannot override PARTITION clause of window: w"),
    ("w AS (ORDER BY p), w2 AS (w ORDER BY k)", "cannot override ORDER BY clause of window: w"),
    ("w AS (ROWS UNBOUNDED PRECEDING), w2 AS (w)", "cannot override frame specification of window: w"),
])
def test_window_chain_errors(run_cli, definition, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP + f"SELECT sum(v) OVER w2 FROM t WINDOW {definition};")
    assert r.exit_code == 1
    assert message in r.stderr
