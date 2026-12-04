import pytest


@pytest.mark.parametrize("container", ["view", "cte"])
def test_copy_select_with_multiple_named_window_definitions(run_cli, container):
    select = """SELECT a,row_number() OVER w AS rn,sum(b) OVER w2 AS total
FROM t WINDOW base AS (ORDER BY a),
w AS (base ROWS UNBOUNDED PRECEDING),
w2 AS (base ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING),
unused AS (PARTITION BY b)"""
    setup = "CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20),(3,30);\n"
    if container=="view":
        sql = setup+f"CREATE VIEW v AS {select}; SELECT * FROM v ORDER BY a; SELECT rn FROM v WHERE a=2;"
    else:
        sql = setup+f"WITH v AS MATERIALIZED ({select}) SELECT x.a,x.rn,x.total,y.rn FROM v x JOIN v y USING(a) ORDER BY x.a;"
    expected = "1|1|30\n2|2|60\n3|3|50\n2\n" if container=="view" else "1|1|30|1\n2|2|60|2\n3|3|50|3\n"
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("frame", ["ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW", "ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING"])
@pytest.mark.parametrize("condition", ["a IN (SELECT k FROM u)", "b IN (SELECT k FROM u)"])
def test_in_select_pushed_into_window_subquery(run_cli, frame, condition):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(1,20),(2,30),(2,40);
CREATE TABLE u(k); INSERT INTO u VALUES(1),(30);
SELECT a,b,total FROM
 (SELECT a,b,sum(b) OVER (PARTITION BY a ORDER BY b {frame}) total FROM t)
WHERE {condition} ORDER BY a,b;
""")
    if condition.startswith("a"):
        expected = "1|10|10\n1|20|30\n" if frame.startswith("ROWS BETWEEN UNBOUNDED") else "1|10|30\n1|20|30\n"
    else:
        expected = "2|30|30\n" if frame.startswith("ROWS BETWEEN UNBOUNDED") else "2|30|70\n"
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("sub_order", ["b", "a,b", "a DESC,b", "a,b DESC", "a NULLS LAST,b"])
@pytest.mark.parametrize("outer_order", ["a,b", "b,a", "a DESC,b DESC", "a,b NULLS LAST", "a+0,b"])
@pytest.mark.parametrize("materialized", [True, False])
def test_subquery_order_matching_prefixes(run_cli, sub_order, outer_order, materialized):
    # LIMIT retains the inner ORDER BY and makes both coroutine and
    # materialized order matching meaningful, without removing any row.
    definition = f"SELECT a,b FROM t ORDER BY {sub_order} LIMIT 10"
    if materialized:
        query = f"WITH q AS MATERIALIZED ({definition}) SELECT a,b FROM q ORDER BY {outer_order}"
    else:
        query = f"SELECT a,b FROM ({definition}) q ORDER BY {outer_order}"
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="CREATE TABLE t(a,b); INSERT INTO t VALUES(1,30),(1,10),(2,20);"+query+";")
    expected = {
        "a,b": "1|10\n1|30\n2|20\n",
        "b,a": "1|10\n2|20\n1|30\n",
        "a DESC,b DESC": "2|20\n1|30\n1|10\n",
        "a,b NULLS LAST": "1|10\n1|30\n2|20\n",
        "a+0,b": "1|10\n1|30\n2|20\n",
    }[outer_order]
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("join_type", ["OUTER", "INNER OUTER", "LEFT INNER", "RIGHT INNER", "LEFT OUTER INNER"])
def test_invalid_join_type_spelling(run_cli, join_type):
    result = run_cli("-batch", ":memory:", stdin=f"CREATE TABLE t(a); SELECT * FROM t {join_type} JOIN t u;")
    assert result.exit_code == 1
    assert f"unknown join type: {join_type}" in result.stderr


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
@pytest.mark.parametrize("pattern,expected", [
    ("a\\ä%", "1\n"),
    ("a\\ÿ%", "2\n"),
    ("\\ä%", "3\n"),
    ("a\\", ""),
])
def test_like_escaped_nonascii_prefix(run_cli, encoding, pattern, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
PRAGMA encoding='{encoding}';
CREATE TABLE t(id INTEGER PRIMARY KEY,v TEXT);
INSERT INTO t VALUES(1,'aäx'),(2,'aÿx'),(3,'äx'),(4,'abc');
CREATE INDEX ti ON t(v COLLATE NOCASE);
SELECT id FROM t WHERE v LIKE '{pattern}' ESCAPE '\\' ORDER BY id;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("suffix", ["c080", "e08080", "f0808080", "edb080", "f4908080", "fe", "80"])
def test_like_bound_pattern_with_malformed_utf8(run_cli, suffix):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(id INTEGER PRIMARY KEY,v TEXT); CREATE INDEX ti ON t(v COLLATE NOCASE);
INSERT INTO t VALUES(1,CAST(x'61{suffix}78' AS TEXT)),(2,'abc');
.parameter init
INSERT INTO temp.sqlite_parameters VALUES('@p',CAST(x'61{suffix}25' AS TEXT));
SELECT id FROM t WHERE v LIKE @p ORDER BY id;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","1\n")


@pytest.mark.parametrize("nth", ["0.0", "-1.0", "0", "-1", "1.5", "1e20", "NULL", "'invalid'"])
def test_nth_value_callback_rejects_nonpositive_and_noninteger_offsets(run_cli, nth):
    result = run_cli("-batch", ":memory:", stdin=f"CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10); SELECT nth_value(b,{nth}) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING EXCLUDE NO OTHERS) FROM t;")
    assert result.exit_code == 1
    assert "second argument to nth_value must be a positive integer" in result.stderr
