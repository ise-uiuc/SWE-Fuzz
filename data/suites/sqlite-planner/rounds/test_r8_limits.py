"""Shell controls for planning interruption and aggregate error cleanup."""
import pytest


@pytest.mark.parametrize("query", [
    "SELECT count(DISTINCT),group_concat(t.a ORDER BY t.b) FROM t,t x,t y",
    "SELECT group_concat(DISTINCT t.a,t.b ORDER BY t.a),sum(t.a ORDER BY t.b) FROM t,t x,t y",
    "SELECT count(DISTINCT),group_concat(t.a ORDER BY t.b) FROM t,t x,t y GROUP BY t.a",
    "SELECT group_concat(DISTINCT t.a,t.b ORDER BY t.a),sum(t.a ORDER BY t.b) FROM t,t x,t y GROUP BY t.a",
])
def test_invalid_distinct_aggregate_with_ordered_accumulators(run_cli, query):
    result = run_cli("-batch", ":memory:", stdin=
                     "CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20);\n"+query+";")
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "", "Parse error near line 2: DISTINCT aggregates must have exactly one argument\n",
    )


@pytest.mark.parametrize("primary", ["a", "a,b"])
@pytest.mark.parametrize("query,expected", [
    ("SELECT a,b FROM wr WHERE c IN ('x','y') ORDER BY a NULLS LAST,b LIMIT 4", "1|10\n2|20\n3|30\n"),
    ("SELECT a,b FROM wr WHERE c IN ('x','y') ORDER BY a DESC NULLS FIRST,b DESC LIMIT 4", "3|30\n2|20\n1|10\n"),
    ("SELECT a,b FROM wr WHERE c IN ('x','y') ORDER BY c,a NULLS LAST,b LIMIT 4", "1|10\n3|30\n2|20\n"),
])
def test_nondefault_null_order_in_appended_primary_key_columns(run_cli, primary, query, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE wr(a INTEGER,b INTEGER,c TEXT,PRIMARY KEY({primary})) WITHOUT ROWID;
INSERT INTO wr VALUES(1,10,'x'),(2,20,'y'),(3,30,'x');
CREATE INDEX wi ON wr(c);
{query};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("onepass", [True, False])
@pytest.mark.parametrize("operation,expected", [
    ("DELETE FROM wr INDEXED BY wi WHERE c='x'", "2|20|y\n"),
    ("UPDATE wr INDEXED BY wi SET b=b+1 WHERE c='x'", "1|11|x\n2|20|y\n3|31|x\n"),
])
def test_without_rowid_secondary_index_mutation(run_cli, onepass, operation, expected):
    prefix = "" if onepass else ".testctrl optimizations -OnePass\n"
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE wr(a INTEGER PRIMARY KEY,b INTEGER,c TEXT) WITHOUT ROWID;
INSERT INTO wr VALUES(1,10,'x'),(2,20,'y'),(3,30,'x');
CREATE INDEX wi ON wr(c);
"""+prefix+operation+";\nSELECT a,b,c FROM wr ORDER BY a;")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", ("" if onepass else "+All -OnePass\n")+expected,
    )
