import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b TEXT); INSERT INTO t VALUES(1,'x'),(2,'y'),(3,'z');
CREATE TABLE u(a INTEGER,b TEXT); INSERT INTO u VALUES(2,'Y'),(4,'W');
CREATE TABLE s(a INTEGER,c); INSERT INTO s VALUES(2,20),(5,50);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT q.a FROM t,(SELECT a FROM t RIGHT JOIN u USING(a) UNION ALL SELECT a FROM s) q WHERE t.a=1 ORDER BY q.a", "2\n2\n4\n5\n"),
    ("SELECT q.a FROM t,(SELECT a FROM s UNION ALL SELECT a FROM t RIGHT JOIN u USING(a)) q WHERE t.a=1 ORDER BY q.a", "2\n2\n4\n5\n"),
    ("SELECT a FROM (SELECT DISTINCT a FROM t UNION ALL SELECT a FROM u) ORDER BY a", "1\n2\n2\n3\n4\n"),
    ("SELECT a FROM (SELECT row_number() OVER () a FROM t UNION ALL SELECT a FROM u) ORDER BY a", "1\n2\n2\n3\n4\n"),
    ("SELECT a FROM (SELECT 9 a UNION ALL SELECT a FROM t) ORDER BY a", "1\n2\n3\n9\n"),
    ("SELECT a FROM (SELECT a FROM t UNION ALL SELECT 9) ORDER BY a", "1\n2\n3\n9\n"),
    ("SELECT a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) ORDER BY (SELECT a)", "1\n2\n2\n3\n4\n"),
    ("SELECT a,b FROM t UNION SELECT a,b FROM u ORDER BY 2 DESC,1 LIMIT 3 OFFSET 1", "2|y\n1|x\n2|Y\n"),
    ("SELECT a,b FROM t INTERSECT SELECT a,lower(b) FROM u ORDER BY 2,1", "2|y\n"),
    ("SELECT a,b FROM t EXCEPT SELECT a,lower(b) FROM u ORDER BY 2,1", "1|x\n3|z\n"),
    ("SELECT a FROM t UNION SELECT a FROM u UNION SELECT a FROM s UNION SELECT 8 ORDER BY 1 DESC LIMIT 1", "8\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM u UNION ALL SELECT a FROM s UNION ALL SELECT 8 ORDER BY 1 DESC LIMIT 3 OFFSET 2", "4\n3\n2\n"),
    ("SELECT a,sum(a) FROM t GROUP BY a ORDER BY a DESC NULLS LAST", "3|3\n2|2\n1|1\n"),
    ("SELECT q.x,count(*) FROM u LEFT JOIN (SELECT a+10 x,a FROM t) q USING(a) GROUP BY q.x ORDER BY q.x", "NULL|1\n12|1\n"),
    ("SELECT q.x,count(*) FROM u LEFT JOIN (SELECT a+10 x,a FROM t) q USING(a) GROUP BY 1 ORDER BY 1", "NULL|1\n12|1\n"),
    ("SELECT * FROM (t FULL JOIN u USING(a)) FULL JOIN s USING(a) ORDER BY a", "1|x|NULL|NULL\n2|y|Y|20\n3|z|NULL|NULL\n4|NULL|W|NULL\n5|NULL|NULL|50\n"),
    ("SELECT t.*,u.* FROM t FULL JOIN u USING(a) ORDER BY coalesce(t.a,u.a)", "1|x|NULL|NULL\n2|y|2|Y\n3|z|NULL|NULL\nNULL|NULL|4|W\n"),
    ("SELECT t.a,u.a,s.a FROM t LEFT JOIN u ON t.a=u.a RIGHT JOIN s ON u.a=s.a WHERE t.a>0 ORDER BY t.a", "2|2|2\n"),
    ("SELECT t.a,u.a,s.a FROM t FULL JOIN u ON t.a=u.a RIGHT JOIN s ON u.a=s.a WHERE t.a>0 ORDER BY t.a", "2|2|2\n"),
    ("SELECT a FROM (SELECT a FROM t WHERE b='y') q LEFT JOIN u USING(a) ORDER BY a", "2\n"),
    ("SELECT u.a,q.b FROM u LEFT JOIN (SELECT a,b FROM t WHERE a>1) q USING(a) ORDER BY u.a", "2|y\n4|NULL\n"),
    ("WITH t AS (SELECT 99 a) SELECT a FROM main.t ORDER BY a", "1\n2\n3\n"),
    ("WITH t AS (SELECT 99 a) UPDATE t SET b='changed' WHERE a=1 RETURNING a,b", "1|changed\n"),
    ("WITH RECURSIVE q(a) AS (SELECT t.a FROM main.t WHERE a=1 UNION ALL SELECT q.a+1 FROM q JOIN (SELECT a FROM t UNION ALL SELECT a FROM u) z ON z.a=q.a+1 WHERE q.a<3) SELECT a FROM q ORDER BY a", "1\n2\n2\n3\n3\n"),
    ("SELECT a FROM generate_series(1,3),t WHERE a=value ORDER BY a", "1\n2\n3\n"),
])
@pytest.mark.parametrize("control", ["", "-OmitOrderBy", "-SimplifyJoin", "-FlttnUnionAll", "-BalancedMerge"])
def test_select_join_and_compound_boundaries(run_cli, query, expected, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = f"+All {control}\n" if control else ""
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=prefix+SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", output+expected)


@pytest.mark.parametrize("query,message", [
    ("WITH RECURSIVE q(a) AS (SELECT missing FROM t UNION ALL SELECT a+1 FROM q WHERE a<3) SELECT * FROM q", "no such column: missing"),
    ("WITH RECURSIVE q(a) AS (SELECT * FROM missing UNION ALL SELECT a+1 FROM q WHERE a<3) SELECT * FROM q", "no such table: missing"),
    ("UPDATE t SET b='q' FROM (t JOIN u ON t.a=u.a)", "target object/alias may not appear in FROM clause: t"),
    ("UPDATE t AS z SET b='q' FROM (t AS z JOIN u ON z.a=u.a)", "target object/alias may not appear in FROM clause: z"),
    ("SELECT * FROM t NATURAL LEFT JOIN u ON 1", "a NATURAL join may not have an ON or USING clause"),
])
def test_nested_from_and_cte_errors(run_cli, query, message):
    result = run_cli("-batch", ":memory:", stdin=SETUP+query+";")
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize("without_rowid", [False, True])
def test_update_from_materialized_ordered_input(run_cli, without_rowid):
    suffix = " WITHOUT ROWID" if without_rowid else ""
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE target(a INTEGER PRIMARY KEY,b){suffix};
INSERT INTO target VALUES(1,0),(2,0),(3,0);
CREATE TABLE input(a,b); INSERT INTO input VALUES(1,10),(2,20),(3,30);
UPDATE target SET b=q.b FROM (SELECT a,b FROM input ORDER BY b DESC LIMIT 2) q
WHERE target.a=q.a;
SELECT a,b FROM target ORDER BY a;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","1|0\n2|20\n3|30\n")


@pytest.mark.parametrize("arms", [499,500])
def test_union_all_flattening_select_count_boundary(run_cli, arms):
    compound = " UNION ALL ".join("SELECT a FROM t" for _ in range(arms))
    result = run_cli("-batch", ":memory:", stdin=f"CREATE TABLE t(a); INSERT INTO t VALUES(1); SELECT q.a,s.a FROM ({compound}) q,t s LIMIT 1;")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","1|1\n")


@pytest.mark.parametrize("rhs,count", [
    ("SELECT a,row_number() OVER (ORDER BY a) FROM t", 3),
    ("SELECT row_number() OVER (ORDER BY a),b FROM t", 3),
    ("SELECT min(a),min(b) FROM t", 1),
    ("SELECT min(a),max(b) FROM t", 0),
    ("SELECT a,b FROM t UNION SELECT a,b FROM t", 3),
])
def test_vector_in_with_window_aggregate_or_compound_rhs(run_cli, rhs, count):
    result = run_cli("-batch", ":memory:", stdin=f"CREATE TABLE t(a,b); INSERT INTO t VALUES(1,1),(2,2),(3,3); CREATE INDEX ti ON t(a,b); SELECT count(*) FROM t WHERE (a,b) IN ({rhs});")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",f"{count}\n")
