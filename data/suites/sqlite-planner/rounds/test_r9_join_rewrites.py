"""Correlated aggregate rewrites, UPDATE FROM, and join constraints."""
import pytest

from test_r9_select_boundaries import SETUP
from test_r2_vtab import probe_extension


@pytest.mark.parametrize("query,expected", [
    ("SELECT sum(a),(SELECT row_number() OVER () ORDER BY sum(a)) FROM t", "6|1\n"),
    ("SELECT sum(a),(SELECT row_number() OVER (ORDER BY sum(a))) FROM t", "6|1\n"),
    ("SELECT (SELECT sum(q.a) FROM u) FROM (SELECT a FROM t) q", "6\n"),
    ("SELECT (SELECT sum(q.a+u.a) FROM u) FROM (SELECT a FROM t) q ORDER BY q.a", "8\n10\n12\n"),
    ("SELECT sum(q.a),(SELECT sum(q.a)) FROM (SELECT a FROM t) q", "6|6\n"),
    ("SELECT sum(t.a),(SELECT sum(t.a) FROM (SELECT c FROM u) q) FROM t", "6|6\n"),
    ("SELECT (SELECT sum(t.a) FROM (SELECT a FROM u) q) FROM t", "6\n"),
    ("SELECT count(*) FROM generate_series(1,3) NATURAL JOIN (SELECT 999 AS start)", "3\n"),
    ("SELECT count(*) FROM (SELECT 999 AS start) NATURAL JOIN generate_series(1,3)", "3\n"),
    ("WITH q AS MATERIALIZED(SELECT * FROM (t FULL JOIN u USING(a))) SELECT count(*) FROM q", "4\n"),
    ("SELECT count(*) FROM (t FULL JOIN u USING(a))", "4\n"),
    ("SELECT DISTINCT row_number() OVER (),row_number() OVER () FROM t ORDER BY 1,2", "1|1\n2|2\n3|3\n"),
    ("SELECT t.a FROM t LEFT JOIN u ON (u.a=1 OR u.b='y') INNER JOIN t AS v ON u.c IS v.c ORDER BY t.a", "1\n2\n3\n"),
    ("SELECT a FROM t WHERE b='y' OR (SELECT a,c)=(SELECT 2,20) ORDER BY a", "2\n"),
])
def test_correlated_and_nested_join_selects(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("source", ["(t AS x JOIN u USING(a))", "(u JOIN t AS x USING(a))", "(u JOIN (t AS x JOIN wr USING(a)) USING(a))"])
def test_update_from_rejects_nested_reuse_of_target_alias(run_cli, source):
    result = run_cli("-batch", ":memory:", stdin=SETUP+f"\nUPDATE t AS x SET c=99 FROM {source};")
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "", "Parse error near line 11: target object/alias may not appear in FROM clause: x\n",
    )


@pytest.mark.parametrize("condition,message", [
    ("(a,c)=(1,2,3)", "row value misused"),
    ("(a,c) IN (1,2,3)", "IN(...) element has 1 term - expected 2"),
    ("(a,c) IN (SELECT a FROM u)", "sub-select returns 1 columns - expected 2"),
])
def test_row_value_constraints_with_mismatched_arity(run_cli, condition, message):
    result = run_cli("-batch", ":memory:", stdin=SETUP+f"\nSELECT a FROM t WHERE {condition};")
    assert (result.exit_code, result.stdout, result.stderr) == (1, "", f"Parse error near line 11: {message}\n")


def test_update_from_grouped_subquery_and_join(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP+"""
UPDATE t SET c=99 FROM (SELECT a FROM u GROUP BY a) q JOIN u ON q.a=u.a WHERE t.a=q.a;
SELECT a,c FROM t ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|10\n2|99\n3|30\n")


def test_aggregate_does_not_flatten_ordered_subquery_when_order_is_preserved(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP+"""
.testctrl optimizations -OmitOrderBy
SELECT count(*) FROM (SELECT a FROM t ORDER BY a) q JOIN u USING(a);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "+All -OmitOrderBy\n1\n")


@pytest.mark.parametrize("predicate,expected", [
    ("2!=v.a", "4\n"),
    ("2 IS NOT v.a", "4\n"),
    ("probe_equal(v.a,3) OR (probe_equal(v.a,2) AND v.b=20)", "2\n"),
])
def test_auxiliary_virtual_predicates_with_nonvirtual_left_operand(run_cli, probe_extension, predicate, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe(0);
SELECT count(*) FROM v WHERE {predicate};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_natural_join_ignores_hidden_json_column_with_same_name(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE ordinary(json INTEGER); INSERT INTO ordinary VALUES(99);
SELECT count(*) FROM json_each('[1,2]') NATURAL JOIN ordinary;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n")
