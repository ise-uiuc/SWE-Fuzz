"""Index plans selected using explicit, deterministic ANALYZE statistics."""
import pytest


def test_partial_index_cannot_replace_a_column_without_affinity(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE raw(a,b); INSERT INTO raw VALUES(1,10),(2,20);
CREATE INDEX pi ON raw(b) WHERE a=1;
SELECT a,b FROM raw INDEXED BY pi WHERE a=1 ORDER BY b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|10\n")


@pytest.mark.parametrize("extra", ["random()%1", "(SELECT 1)", "abs(a)"])
def test_unique_order_key_precedes_an_expression_with_no_table_dependencies(run_cli, extra):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER PRIMARY KEY); INSERT INTO t VALUES(1),(2),(3);
SELECT a FROM t ORDER BY a,{extra};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n2\n3\n")


def test_nested_from_expansion_when_all_rowid_aliases_are_shadowed(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE s(rowid,_rowid_,oid); INSERT INTO s VALUES(1,2,3);
SELECT s.* FROM (s JOIN (SELECT 9 AS x));
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|2|3\n")


def test_column_names_when_both_legacy_naming_pragmas_are_disabled(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
PRAGMA short_column_names=OFF; PRAGMA full_column_names=OFF;
CREATE TABLE t(a); INSERT INTO t VALUES(1);
.headers on
SELECT t.a,a+1 FROM t;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "t.a|a+1\n1|2\n")


@pytest.mark.parametrize("comparison,expected", [("b>a", "1\n2\n"), ("b<a", "1\n3\n")])
def test_or_combination_preserves_commuted_comparison_direction(run_cli, comparison, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER); INSERT INTO t VALUES(1,1),(1,2),(2,1);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
SELECT rowid FROM t WHERE a=b OR {comparison} ORDER BY rowid;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_unique_skip_scan_with_in_constraint_is_not_a_single_row_loop(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(1,20,'y'),(2,10,'z'),(3,30,'w');
CREATE UNIQUE INDEX ti ON t(a,b); ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000 100000 1'; ANALYZE sqlite_schema;
.eqp on
SELECT a,b,c FROM t INDEXED BY ti WHERE b IN (10,20) ORDER BY a,b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "QUERY PLAN\n`--SEARCH t USING INDEX ti (ANY(a) AND b=?)\n1|10|x\n1|20|y\n2|10|z\n",
    )


JOIN_SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a); CREATE INDEX ub ON u(b);
ANALYZE; UPDATE sqlite_stat1 SET stat='1000000 1'; ANALYZE sqlite_schema;
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON (u.a=1 OR u.b=20) INNER JOIN t AS v ON u.c IS v.c ORDER BY t.a", "1|2\n2|2\n3|2\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON (u.a=t.a OR u.b=t.b) INNER JOIN t AS v ON u.c IS v.c ORDER BY t.a", "2|2\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON (u.a=t.a OR u.b=t.b) WHERE u.c IS NULL ORDER BY t.a", "1|NULL\n3|NULL\n"),
])
def test_multi_index_or_in_left_join_defers_where_and_inner_on_terms(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=JOIN_SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("operation,expected", [
    ("INSERT INTO log SELECT c FROM t WHERE a=1 OR b=20", "x\ny\n"),
    ("UPDATE t SET c=upper(c) WHERE a=1 OR b=20; INSERT INTO log SELECT c FROM t", "X\nY\nz\n"),
])
def test_multi_index_or_reads_in_a_statement_that_writes(run_cli, operation, expected):
    result = run_cli("-batch", ":memory:", stdin=JOIN_SETUP+"CREATE TABLE log(x);\n"+operation+";\nSELECT x FROM log ORDER BY x;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("fault", [False, True])
def test_without_rowid_covering_secondary_index_fault_control(run_cli, fault):
    prefix = ".testctrl fault_install --id 700 on\n" if fault else ""
    result = run_cli("-batch", "-unsafe-testing", ":memory:", stdin="""
CREATE TABLE w(a PRIMARY KEY,b,c) WITHOUT ROWID;
INSERT INTO w VALUES(1,2,3),(4,5,6); CREATE INDEX wi ON w(b);
"""+prefix+"DELETE FROM w INDEXED BY wi WHERE b=2;\nSELECT a,b,c FROM w;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "4|5|6\n")
