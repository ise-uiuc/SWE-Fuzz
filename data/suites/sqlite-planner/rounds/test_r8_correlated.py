"""Correlated WHERE terms, subtype propagation, and CTE scan controls."""
import pytest


@pytest.mark.parametrize("index", ["a", "a,b", "b,a"])
def test_two_correlated_subqueries_are_deferred_in_the_same_index_loop(run_cli, index):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b TEXT,c INTEGER);
INSERT INTO t VALUES(1,'x',10),(2,'y',20),(3,'z',30);
CREATE INDEX ti ON t({index});
CREATE TABLE u(a INTEGER,b TEXT); INSERT INTO u VALUES(2,'y'),(4,'w');
SELECT a FROM t INDEXED BY ti
WHERE a=(SELECT u.a FROM u WHERE u.a=t.a)
  AND b=(SELECT u.b FROM u WHERE u.a=t.a) AND c>0 ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n")


@pytest.mark.parametrize("value", ["json('1')", "json_quote(1)", "iif(1,json('1'),'no')"])
def test_json_constant_does_not_replace_a_column_with_a_subtyped_value(run_cli, value):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a TEXT,b INTEGER); INSERT INTO t VALUES('1',1),('2',2);
SELECT json_array(a) FROM t WHERE a={value} AND b>0;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", '["1"]\n')


@pytest.mark.parametrize("materialization", ["", "NOT MATERIALIZED", "MATERIALIZED"])
@pytest.mark.parametrize("control", ["-Coroutines", "-QueryFlattener", "-Coroutines -QueryFlattener"])
def test_reverse_scan_of_cte_without_requested_materialization(run_cli, materialization, control):
    banners = {
        "-Coroutines": "+All -Coroutines\n",
        "-QueryFlattener": "+All -QueryFlattener\n",
        "-Coroutines -QueryFlattener": "+All -QueryFlattener -Coroutines\n",
    }
    result = run_cli("-batch", ":memory:", stdin=f"""
.testctrl optimizations {control}
PRAGMA reverse_unordered_selects=ON;
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2),(3);
WITH q AS {materialization} (SELECT a FROM t LIMIT 3)
SELECT sum(a),count(*) FROM q;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banners[control]+"6|3\n")


@pytest.mark.parametrize("width", [63,64,70])
def test_partial_index_constant_in_column_beyond_mask_width(run_cli, width):
    columns = ",".join(f"c{i} TEXT" for i in range(width+1))
    row = ",".join(["'x'"]*width+["'yes'"])
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t({columns}); INSERT INTO t VALUES({row});
CREATE INDEX pi ON t(c0) WHERE c{width}='yes';
SELECT c{width} FROM t INDEXED BY pi WHERE c{width}='yes';
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "yes\n")


def test_partial_index_predicate_that_compares_different_affinities(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a TEXT,b INTEGER); INSERT INTO t VALUES('01',1),('1',2),('2',3);
CREATE INDEX pi ON t(b) WHERE a=CAST('1' AS INTEGER);
SELECT a FROM t INDEXED BY pi WHERE a=CAST('1' AS INTEGER) ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "01\n1\n")


def test_order_expression_matches_later_column_of_mixed_expression_index(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b INTEGER); INSERT INTO t VALUES(2,-30),(1,-10),(1,-20);
CREATE INDEX ti ON t(a,abs(b));
SELECT a,abs(b) FROM t ORDER BY abs(b),a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|10\n1|20\n2|30\n")
