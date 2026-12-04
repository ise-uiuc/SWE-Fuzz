import pytest


@pytest.mark.parametrize("query,expected", [
    ("SELECT a,b,c FROM t WHERE rowid=a ORDER BY a", "1|10|x\n2|20|y\n3|30|z\n"),
    ("SELECT a,b,c FROM t WHERE a=b ORDER BY a", ""),
    ("SELECT c FROM t WHERE a=2", "y\n"),
    ("SELECT c FROM t WHERE a IS 2", "y\n"),
    ("SELECT a,q.x FROM t JOIN (SELECT DISTINCT b AS x FROM t) q ON q.x=t.b ORDER BY a", "1|10\n2|20\n3|30\n"),
    ("SELECT sum(DISTINCT b) FILTER(WHERE a>1) FROM t", "50\n"),
    ("SELECT a,last_value(b) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND CURRENT ROW) FROM t ORDER BY a", "1|10\n2|20\n3|30\n"),
    ("SELECT json_group_array(1) OVER () FROM t", "[1,1,1]\n"*3),
    ("SELECT a FROM t WHERE (2,20)>(a,b) ORDER BY a", "1\n"),
    ("SELECT a FROM t WHERE (SELECT 2,20)>(a,b) ORDER BY a", "1\n"),
    ("SELECT t.a FROM t JOIN t AS r WHERE (t.a,r.b)>(1,20) ORDER BY t.a,r.a", "1\n2\n2\n2\n3\n3\n3\n"),
])
def test_unique_shortcuts_and_window_rewrite_shapes(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER NOT NULL UNIQUE,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ti ON t(a,b);
"""+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_distinct_result_exceeds_ordering_mask_width(run_cli):
    columns = ",".join(f"c{i}" for i in range(65))
    values = ",".join(str(i) for i in range(65))
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t({columns}); INSERT INTO t VALUES({values}),({values});
CREATE INDEX ti ON t(c0,c1);
SELECT DISTINCT {columns} FROM t;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", values.replace(",", "|")+"\n")


def test_unique_shortcut_rejects_long_and_partial_keys(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a,b,c,d,payload);
CREATE UNIQUE INDEX long_key ON t(a,b,c,d);
CREATE UNIQUE INDEX partial_key ON t(a,b) WHERE c>0;
INSERT INTO t VALUES(1,2,3,4,'hit'),(2,3,4,5,'other');
SELECT payload FROM t WHERE a=1 AND b=2 AND c=3 AND d=4;
SELECT payload FROM t WHERE a=1 AND b=2 AND c>0;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "hit\nhit\n")


def test_materialized_views_of_same_name_in_different_schemas(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
ATTACH ':memory:' AS aux;
CREATE TABLE main.t(a); INSERT INTO main.t VALUES(1),(2);
CREATE TABLE aux.t(a); INSERT INTO aux.t VALUES(3),(4);
CREATE VIEW main.v AS SELECT DISTINCT a FROM t;
CREATE VIEW aux.v AS SELECT DISTINCT a FROM t;
SELECT x.a,y.a FROM main.v x CROSS JOIN aux.v y ORDER BY x.a,y.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|3\n1|4\n2|3\n2|4\n")


def test_nested_from_table_has_no_unshadowed_rowid_alias(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(rowid,_rowid_,oid,a); INSERT INTO t VALUES(1,2,3,4);
SELECT t.rowid,t._rowid_,t.oid,t.a FROM (t JOIN (SELECT 1 AS x) q);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|2|3|4\n")


@pytest.mark.parametrize("sql", [
    "CREATE TABLE l(b); CREATE TABLE r(a); SELECT * FROM l JOIN r USING(a);",
    "CREATE TABLE l(a,b); CREATE TABLE r(a,b); CREATE TABLE s(a); SELECT * FROM l JOIN r USING(b) RIGHT JOIN s USING(a);",
])
def test_missing_or_ambiguous_using_columns(run_cli, sql):
    result = run_cli("-batch", ":memory:", stdin=sql)
    message = ("ambiguous reference to a in USING()" if "RIGHT" in sql else
               "cannot join using column a - column not present in both tables")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert message in result.stderr


@pytest.mark.parametrize("query,expected", [
    ("SELECT a,(SELECT value FROM generate_series(1,5) g WHERE g.value=t.a LIMIT 1) FROM t ORDER BY a", "1|1\n2|2\n3|3\n"),
    ("SELECT a,(SELECT value FROM generate_series(1,5) g WHERE t.a=g.value LIMIT 1) FROM t ORDER BY a", "1|1\n2|2\n3|3\n"),
    ("SELECT a,(SELECT value FROM generate_series(1,5) g ORDER BY t.a LIMIT 1) FROM t ORDER BY a", "1|1\n2|1\n3|1\n"),
    ("SELECT a,(SELECT value FROM generate_series(1,5) g ORDER BY t.c COLLATE NOCASE LIMIT 1) FROM t ORDER BY a", "1|1\n2|1\n3|1\n"),
    ("SELECT a,(SELECT value FROM generate_series(1,5) g WHERE t.a=g.value AND value IS NOT NULL LIMIT 1) FROM t ORDER BY a", "1|1\n2|2\n3|3\n"),
])
def test_correlated_virtual_terms_and_limit_pushdown(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a,b,c); INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
"""+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)
