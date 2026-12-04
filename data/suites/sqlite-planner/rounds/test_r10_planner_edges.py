"""Planner decisions with explicit statistics and outer-join IN loops."""
import pytest

from test_r10_shapes import SETUP


@pytest.mark.parametrize("query,expected", [
    ("SELECT DISTINCT value FROM generate_series(1,5) ORDER BY value DESC,start", "5\n4\n3\n2\n1\n"),
    ("SELECT DISTINCT value FROM generate_series(1,5) ORDER BY value,start", "1\n2\n3\n4\n5\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 3) q ORDER BY abs(a)", "1\n2\n3\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON (u.a,u.b) IN (SELECT a,b FROM u WHERE a=2) ORDER BY t.a", "1|2\n2|2\n3|2\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON (u.a,u.b) IN (SELECT a,b FROM u WHERE a=99) ORDER BY t.a", "1|NULL\n2|NULL\n3|NULL\n"),
    ("SELECT min(b) FILTER(WHERE a>0) FROM t", "10\n"),
    ("SELECT count(DISTINCT a) FROM t LEFT JOIN u USING(a)", "3\n"),
])
def test_order_and_outer_in_loops(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP+
                     "CREATE INDEX uab ON u(a,b);\n"+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("column", ["a", "c"])
def test_without_rowid_secondary_index_appended_column_null_order(run_cli, column):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE w(a INTEGER PRIMARY KEY,b INTEGER,c INTEGER) WITHOUT ROWID;
INSERT INTO w VALUES(1,9,NULL),(2,9,20),(3,8,30);
CREATE INDEX wi ON w(b,c);
SELECT a FROM w INDEXED BY wi WHERE b=9 {'AND c IS NULL' if column=='a' else ''}
ORDER BY {column} NULLS LAST;
""")
    expected = "1\n" if column == "a" else "2\n1\n"
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_flattening_inside_trigger_keeps_outer_parse_cleanup(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP+"""
CREATE TABLE log(x);
CREATE TRIGGER collect AFTER INSERT ON u BEGIN
  INSERT INTO log SELECT a FROM (SELECT a FROM t) WHERE a=new.a;
END;
INSERT INTO u VALUES(3,30,'new');
SELECT x FROM log;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "3\n")


@pytest.mark.parametrize("stat", [
    "1000000 100000 10000 1", "1000000 1 100000 1",
    "1000000 100000 1 100000", "1000000 1000000 1000000 1",
    "1000000 100000 100000 100000", "1000000 1 1 1",
])
@pytest.mark.parametrize("predicate", [
    "b=10 AND c=100", "b IN (10,20) AND c=100",
    "a IN (1,2) AND b=10 AND c=100", "b=10 AND c>=100",
    "b=10 AND c IN (100,200)", "b>=10 AND c=100",
])
def test_skip_scan_loop_cost_subsets(run_cli, stat, predicate):
    # Deliberately uneven statistics are valid inputs to the planner.
    # The actual rows satisfy every predicate, independent of the estimates.
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER,c INTEGER,payload TEXT);
INSERT INTO t VALUES(1,10,100,'x'),(2,10,100,'y');
CREATE INDEX abc ON t(a,b,c); CREATE INDEX acb ON t(a,c,b);
CREATE INDEX bc ON t(b,c); ANALYZE;
UPDATE sqlite_stat1 SET stat='{stat}' WHERE idx IN ('abc','acb');
UPDATE sqlite_stat1 SET stat='1000000 100000 1' WHERE idx='bc';
ANALYZE sqlite_schema;
SELECT a,payload FROM t WHERE {predicate} ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|x\n2|y\n")
