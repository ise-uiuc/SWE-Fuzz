import pytest

from test_r3_memory import heap_extension


SETUP = """
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER NOT NULL,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,1,10,'x'),(2,2,20,'y'),(3,3,30,'z');
CREATE TABLE u(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,2,20,'y'),(4,4,40,'w');
CREATE INDEX ta ON t(a,b); CREATE INDEX tb ON t(b,a);
CREATE INDEX tx ON t(a+b); CREATE INDEX ua ON u(a,b);
CREATE INDEX ux ON u(lower(c));
CREATE TABLE result(x);
"""

QUERIES = [
    "CREATE VIEW v AS SELECT row_number() OVER w rn,sum(b) OVER z total FROM t WINDOW w AS (ORDER BY a),z AS (w ROWS 1 PRECEDING); INSERT INTO result SELECT rn FROM v",
    "INSERT INTO result SELECT a FROM t UNION SELECT a FROM u UNION SELECT b FROM t UNION SELECT b FROM u ORDER BY 1 COLLATE NOCASE LIMIT 3 OFFSET 1",
    "CREATE TABLE saved AS SELECT a,b FROM t UNION SELECT a,b FROM u ORDER BY 2,1",
    "CREATE TABLE saved AS SELECT q.*,r.* FROM (SELECT * FROM t FULL JOIN u USING(a)) q FULL JOIN t r USING(a)",
    "INSERT INTO result SELECT q.x FROM u LEFT JOIN (SELECT a+10 x,a FROM t WHERE a>1) q USING(a) GROUP BY q.x ORDER BY q.x",
    "INSERT INTO result SELECT sum(t.a) FROM t RIGHT JOIN u ON t.a=u.a WHERE u.a IN (1,2,3,4)",
    "INSERT INTO result SELECT a FROM t WHERE a=1 OR b=20 OR (a+b)=33 ORDER BY c",
    "INSERT INTO result SELECT value FROM generate_series(1,10) WHERE (value,start)=(3,1) LIMIT 2 OFFSET 0",
    "CREATE TABLE saved AS WITH q AS MATERIALIZED (SELECT row_number() OVER w rn,b FROM t WINDOW w AS (ORDER BY a)) SELECT x.rn,y.rn,z.rn FROM q x,q y,q z WHERE x.rn=y.rn AND y.rn=z.rn",
    "INSERT INTO result SELECT sum(b) OVER (PARTITION BY c ORDER BY a) FROM t WHERE a IN (SELECT a FROM u)",
    "INSERT INTO result SELECT t.a FROM t WHERE EXISTS(SELECT 1 FROM u WHERE u.a=t.a) AND EXISTS(SELECT 1 FROM u WHERE u.b=t.b)",
    "INSERT INTO result SELECT count(*) FROM (SELECT a FROM t UNION ALL SELECT a FROM u) ORDER BY 1",
    "CREATE TABLE saved AS SELECT rowid,rowid,rowid AS 'rowid:1',a,a,a AS 'a:1',c AS '',c AS '' FROM t",
    "CREATE TABLE saved AS WITH q AS (SELECT a FROM t UNION SELECT a FROM u ORDER BY a COLLATE NOCASE) SELECT a FROM q",
]


@pytest.mark.parametrize("query,expected", list(zip(QUERIES, [
    "3|3|6\n", "3|3|9\n", "0|0|0\n", "0|0|0\n", "2|1|12\n",
    "1|1|2\n", "3|3|6\n", "1|1|3\n", "0|0|0\n", "1|1|20\n",
    "1|1|2\n", "1|1|5\n", "0|0|0\n", "0|0|0\n",
])))
def test_heap_limited_rewrites_without_pressure(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin=SETUP+query+"; SELECT count(*),count(x),coalesce(sum(x),0) FROM result;")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("query", QUERIES)
@pytest.mark.parametrize("budget", range(4096,49153,128))
def test_new_rewrites_under_explicit_heap_limit(run_cli, heap_extension, query, budget):
    # Every planner statement is silent. The final allocation exceeds all
    # budgets and checks that the shell reports SQLITE_NOMEM and stays alive.
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                     f".load {heap_extension}\n"+SETUP+f"SELECT heap_budget({budget});\n"+query+";\nSELECT hex(zeroblob(2000000));")
    assert result.exit_code == 1
    assert result.stdout == f"{budget}\n"
    assert "out of memory" in result.stderr


@pytest.mark.parametrize("function", [
    "row_number()", "dense_rank()", "rank()", "percent_rank()", "cume_dist()",
    "ntile(2)", "last_value(b)", "first_value(b)", "nth_value(b,2)",
])
@pytest.mark.parametrize("budget", range(0,16385,32))
def test_window_execution_with_heap_limit_set_by_input_row(run_cli, heap_extension, function, budget):
    # Set the limit during execution, after the SQL has been compiled.
    # EXCLUDE uses first_value/nth_value callbacks rather than direct lookup.
    frame = "ROWS BETWEEN 1 PRECEDING AND CURRENT ROW EXCLUDE NO OTHERS"
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=f"""
.load {heap_extension}
CREATE TABLE t(id INTEGER PRIMARY KEY,b); INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE TABLE result(x);
SELECT {budget};
INSERT INTO result SELECT {function} OVER (ORDER BY id {frame}) FROM t WHERE heap_budget({budget})>=0;
SELECT hex(zeroblob(2000000));
""")
    assert result.exit_code == 1
    assert result.stdout == f"{budget}\n"
    assert "out of memory" in result.stderr


@pytest.mark.parametrize("budget", [n for n in range(0,16385,8) if n%32])
def test_small_row_number_context_allocation(run_cli, heap_extension, budget):
    test_window_execution_with_heap_limit_set_by_input_row(run_cli, heap_extension, "row_number()", budget)


@pytest.mark.parametrize("budget", range(0,16385,32))
def test_last_value_sliding_frame_execution_heap_limit(run_cli, heap_extension, budget):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=f"""
.load {heap_extension}
CREATE TABLE t(id INTEGER PRIMARY KEY,b); INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE TABLE result(x);
SELECT {budget};
INSERT INTO result SELECT last_value(b) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)
FROM t WHERE heap_budget({budget})>=0;
SELECT hex(zeroblob(2000000));
""")
    assert result.exit_code == 1
    assert result.stdout == f"{budget}\n"
    assert "out of memory" in result.stderr
