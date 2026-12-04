import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE TABLE u(a INTEGER,b INTEGER);
INSERT INTO u VALUES(2,20),(4,40);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT sum(q.x) FILTER(WHERE q.a>1) FROM (SELECT a,b x FROM t) q", "50\n"),
    ("SELECT q.a,(SELECT sum(q.x)) FROM (SELECT a,b x FROM t) q GROUP BY q.a ORDER BY q.a", "1|10\n2|20\n3|30\n"),
    ("SELECT sum(q.x) FILTER(WHERE q.a>1),sum(q.x ORDER BY q.a) FROM (SELECT a,b x FROM t) q", "50|60\n"),
    ("SELECT TRUE FROM (SELECT TRUE flag FROM t) WHERE flag", "1\n1\n1\n"),
    ("SELECT q.flag FROM (SELECT TRUE flag FROM t) q", "1\n1\n1\n"),
    ("SELECT r.x FROM u LEFT JOIN (SELECT a,(SELECT b FROM t j WHERE j.a=t.a) x FROM t) r ON u.a=r.a ORDER BY u.a", "20\nNULL\n"),
    ("SELECT q.a FROM (SELECT a FROM t WHERE b<30) q WHERE a>1", "2\n"),
    ("SELECT q.a FROM (SELECT a FROM t WHERE b<30 UNION ALL SELECT a FROM u WHERE b<30) q WHERE a>1 ORDER BY a", "2\n2\n"),
    ("SELECT count(*) FROM (SELECT a FROM t ORDER BY a LIMIT 2) q", "2\n"),
    ("SELECT q.a FROM (SELECT a FROM t ORDER BY a LIMIT 2) q ORDER BY a DESC", "2\n1\n"),
    ("WITH q AS MATERIALIZED (SELECT a,b FROM t ORDER BY a,b LIMIT 2) SELECT a,b FROM q ORDER BY a DESC,b DESC", "2|20\n1|10\n"),
    ("WITH q AS MATERIALIZED (SELECT a,b FROM t ORDER BY a,b LIMIT 2) SELECT a,b FROM q ORDER BY a DESC,b ASC", "2|20\n1|10\n"),
    ("WITH q AS MATERIALIZED (SELECT a,b FROM t ORDER BY a,b LIMIT 2) SELECT a,b FROM q ORDER BY a NULLS LAST,b", "1|10\n2|20\n"),
    ("SELECT DISTINCT q.a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q ORDER BY a", "1\n2\n3\n4\n"),
    ("SELECT q.a FROM (SELECT DISTINCT a FROM t UNION ALL SELECT a FROM u) q ORDER BY a", "1\n2\n2\n3\n4\n"),
    ("SELECT q.a FROM (SELECT a FROM t UNION ALL SELECT row_number() OVER () FROM u) q ORDER BY a", "1\n1\n2\n2\n3\n"),
    ("SELECT count(*) FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q WHERE a>1", "4\n"),
])
@pytest.mark.parametrize("control", ["", ".testctrl optimizations -OmitOrderBy\n", ".testctrl optimizations -Coroutines\n"])
def test_subquery_expression_and_order_substitution(run_cli, query, expected, control):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=control + SETUP + query + ";")
    prefix = control.replace(".testctrl optimizations ", "+All ")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",prefix + expected)


@pytest.mark.parametrize("first,second,type_name,values", [
    ("CAST(1 AS NUMERIC)", "2", "NUM", "1|integer\n2|integer\n"),
    ("CAST(1 AS REAL)", "2", "NUM", "1.0|real\n2|integer\n"),
    ("CAST(1 AS TEXT)", "2", "", "1|text\n2|integer\n"),
    ("CAST(1 AS INTEGER)", "'two'", "", "1|integer\ntwo|text\n"),
    ("1", "CAST(2 AS NUMERIC)", "NUM", "1|integer\n2|integer\n"),
])
def test_compound_create_table_column_affinity(run_cli, first, second, type_name, values):
    sql = f"""
CREATE TABLE saved AS SELECT {first} AS a UNION ALL SELECT {second};
SELECT name,type FROM pragma_table_info('saved');
SELECT a,typeof(a) FROM saved ORDER BY rowid;
"""
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",f"a|{type_name}\n"+values)


@pytest.mark.parametrize("query", [
    "SELECT p FROM (SELECT (1,2) p FROM t)",
    "CREATE VIEW v AS SELECT (1,2) p FROM t; SELECT p FROM v",
])
def test_subquery_vector_result_validation(run_cli, query):
    result = run_cli("-batch", ":memory:", stdin=SETUP + query + ";")
    assert result.exit_code == 1
    assert "row value misused" in result.stderr
