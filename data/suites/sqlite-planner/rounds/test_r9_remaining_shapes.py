"""Additional expression, virtual-table and nested-FROM planner shapes."""
import pytest

from test_r2_vtab import probe_extension


@pytest.mark.parametrize("predicate,expected", [
    ("t.a=u.b OR u.b>t.a", "1|1\n1|2\n1|4\n2|2\n2|4\n3|4\n"),
    ("t.a=u.b OR u.b<t.a", "1|1\n2|1\n2|2\n3|1\n3|2\n"),
])
def test_commuted_or_terms_between_tables_with_identical_collations(run_cli, predicate, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(1),(2),(3);
CREATE TABLE u(b INTEGER); INSERT INTO u VALUES(1),(2),(4);
CREATE INDEX ta ON t(a); CREATE INDEX ub ON u(b);
SELECT t.a,u.b FROM t CROSS JOIN u WHERE {predicate} ORDER BY t.a,u.b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("predicate,expected", [
    ("(5,a)>(3,1)", "1|1\n1|2\n2|1\n"),
    ("5=a", ""),
    ("(5,a)<(6,1)", "1|1\n1|2\n2|1\n"),
])
def test_constant_expression_index_is_not_a_where_constraint(run_cli, predicate, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,1),(1,2),(2,1);
CREATE INDEX ti ON t(5,a);
SELECT a,b FROM t WHERE {predicate} ORDER BY a,b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_aliased_nested_join_expands_shadowed_rowid_names(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE s(rowid,_rowid_,oid); INSERT INTO s VALUES(1,2,3);
SELECT s.* FROM (s JOIN (SELECT 9 AS x)) AS j;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|2|3\n")


@pytest.mark.parametrize("fault", [False, True])
def test_without_rowid_update_can_read_a_covering_secondary_index(run_cli, fault):
    prefix = ".testctrl fault_install --id 700 on\n" if fault else ""
    result = run_cli("-batch", "-unsafe-testing", ":memory:", stdin="""
CREATE TABLE w(a PRIMARY KEY,b,c) WITHOUT ROWID;
INSERT INTO w VALUES(1,2,3),(4,5,6); CREATE INDEX wi ON w(b);
"""+prefix+"UPDATE w INDEXED BY wi SET c=99 WHERE b=2;\nSELECT a,b,c FROM w ORDER BY a;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|2|99\n4|5|6\n")


def test_virtual_in_plan_retains_no_outer_dependencies_after_subset_rejection(run_cli, probe_extension):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe(0);
CREATE TABLE l(x INTEGER,tag TEXT); INSERT INTO l VALUES(1,'X');
CREATE TABLE r(y INTEGER); INSERT INTO r VALUES(9),(19);
SELECT count(*) FROM l,v,r WHERE v.a IN (1,2) AND v.b=l.x+r.y AND v.c=l.tag;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n")


@pytest.mark.parametrize("order,expected", [
    ("abs(a) COLLATE BINARY", "1\n2\n3\n4\n5\n"),
    ("rowid COLLATE BINARY", "1\n2\n3\n4\n5\n"),
])
def test_virtual_order_metadata_with_collated_expression(run_cli, probe_extension, order, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe(0);
SELECT a FROM v ORDER BY {order};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("from_clause", [
    "generate_series(1,2) g JOIN t ON 1 LEFT JOIN t r ON r.a=t.a",
    "t LEFT JOIN t r ON r.a=t.a JOIN generate_series(1,2) g ON 1",
    "generate_series(1,2) g JOIN t ON 1 JOIN t r ON r.a=t.a",
])
def test_table_function_arguments_before_and_after_an_outer_join(run_cli, from_clause):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2);
SELECT t.a,g.value FROM {from_clause} ORDER BY t.a,g.value;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|1\n1|2\n2|1\n2|2\n")


def test_automatic_index_on_later_unique_field_of_an_analyzed_index(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(k); INSERT INTO t VALUES(1),(2),(3);
CREATE TABLE u(b INTEGER,a INTEGER,c TEXT); INSERT INTO u VALUES(9,1,'x'),(9,2,'y');
CREATE INDEX ui ON u(b,a); ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000' WHERE tbl='t';
UPDATE sqlite_stat1 SET stat='1000000 10 1' WHERE idx='ui';
ANALYZE sqlite_schema;
SELECT t.k,u.c FROM t CROSS JOIN u WHERE t.k=u.a ORDER BY t.k;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|x\n2|y\n")
