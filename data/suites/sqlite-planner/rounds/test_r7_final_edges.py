import pytest


@pytest.mark.parametrize("query", [
    "SELECT row_number() OVER (missing ROWS UNBOUNDED PRECEDING) FROM t",
    "SELECT row_number() OVER w FROM t WINDOW first AS (),w AS (missing ROWS UNBOUNDED PRECEDING)",
])
def test_missing_base_window_is_reported_when_inheriting_a_frame(run_cli, query):
    result = run_cli("-batch", ":memory:", stdin=
                     "CREATE TABLE t(a); INSERT INTO t VALUES(1),(2);\n"+query+";")
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "", "Parse error near line 2: no such window: missing\n",
    )


@pytest.mark.parametrize("join_column", [1,2])
@pytest.mark.parametrize("stat", ["1000 1000 1 noskipscan", "1000 1000 1"])
def test_automatic_index_includes_already_constrained_primary_key_columns(run_cli, join_column, stat):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE outer_t(a INTEGER); INSERT INTO outer_t VALUES(1),(2),(3);
CREATE TABLE wide(c0 INTEGER,c1 INTEGER,c2 INTEGER,payload TEXT,
                 PRIMARY KEY(c0,c1)) WITHOUT ROWID;
INSERT INTO wide VALUES(9,1,1,'one'),(9,2,2,'two');
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000' WHERE tbl='outer_t';
UPDATE sqlite_stat1 SET stat='{stat}' WHERE tbl='wide';
ANALYZE sqlite_schema;
SELECT x.a,y.c0,y.c1,y.payload FROM outer_t x CROSS JOIN wide y
WHERE y.c{join_column}=x.a ORDER BY x.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|9|1|one\n2|9|2|two\n")


def test_distinct_tiny_table_with_expression_sort_cost(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(1),(2);
CREATE INDEX ta ON t(a); ANALYZE;
UPDATE sqlite_stat1 SET stat='1 1'; ANALYZE sqlite_schema;
SELECT DISTINCT a FROM t ORDER BY abs(a),a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n2\n")


@pytest.mark.parametrize("query,expected", [
    ("VALUES(row_number() OVER ()),(row_number() OVER ())", "1\n1\n"),
    ("VALUES(sum(1) OVER ()),(sum(2) OVER ())", "1\n2\n"),
    ("VALUES(7),(row_number() OVER ()),(9)", "7\n1\n9\n"),
    ("VALUES(row_number() OVER ()),(7),(9)", "1\n7\n9\n"),
    ("VALUES(7),(9),(row_number() OVER ())", "7\n9\n1\n"),
    ("SELECT (VALUES(row_number() OVER ()),(7),(9))", "1\n"),
    ("SELECT (VALUES(7),(row_number() OVER ()),(9))", "7\n"),
])
def test_window_functions_in_values_force_general_compound_select(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin=query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("operator", ["UNION", "UNION ALL", "EXCEPT", "INTERSECT"])
def test_ordered_compound_select_discarded_by_a_trigger(run_cli, operator):
    result = run_cli("-batch", ":memory:", stdin=f"""
.testctrl optimizations -OmitOrderBy
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2);
CREATE TABLE log(a);
CREATE TRIGGER tr AFTER INSERT ON log BEGIN
  SELECT a FROM t {operator} SELECT a+10 FROM t ORDER BY 1;
END;
INSERT INTO log VALUES(7),(8);
SELECT a FROM log ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "+All -OmitOrderBy\n7\n8\n")
