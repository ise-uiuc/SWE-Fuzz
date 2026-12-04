"""Late join, virtual IN, scan and SELECT preparation paths in the CLI."""
import pytest

from test_r2_vtab import probe_extension
from test_r6_resources import query_policy
from test_r10_shapes import SETUP


def test_ctas_rejects_subquery_nesting_at_limit_one(run_cli):
    result = run_cli("-batch", ":memory:", stdin=
                     ".limit expr_depth 1\nCREATE TABLE copied AS SELECT 7;\n")
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "", "Parse error near line 2: VIEWs and/or subqueries nested too deep\n",
    )


@pytest.mark.parametrize("predicate,order,expected", [
    ("c>=1", "b", "1\n2\n3\n"),
    ("c>=1", "b DESC", "3\n2\n1\n"),
    ("c<=2", "b", "1\n2\n"),
    ("c>1", "b", "2\n3\n"),
])
@pytest.mark.parametrize("stat,in_size", [
    ("1000000 1 1 1",3), ("1000000 10 1 1",25),
    ("1000000 20 1 1",25), ("1000000 100 1 1",25),
])
def test_in_seek_scan_with_open_and_closed_range(run_cli, predicate, order, expected, stat, in_size):
    members = ",".join(str(i) for i in range(1,in_size+1))
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE u(a,b,c); INSERT INTO u VALUES(1,1,1),(1,2,2),(1,3,3);
CREATE INDEX ui ON u(a,b,c); ANALYZE;
UPDATE sqlite_stat1 SET stat='{stat}'; ANALYZE sqlite_schema;
SELECT b FROM u INDEXED BY ui WHERE a=1 AND b IN ({members}) AND {predicate}
ORDER BY {order};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("join,expected", [
    ("LEFT JOIN r ON r.a=u.a", "1|NULL\n2|2\n3|NULL\n"),
    ("JOIN s ON s.a=t.a RIGHT JOIN r ON r.a=t.a", "2|2\n3|3\n"),
    ("RIGHT JOIN r ON r.a=t.a JOIN s ON s.a=r.a", "2|2\n3|3\n"),
])
def test_left_join_omission_with_following_on_clauses(run_cli, join, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(1),(2),(3);
CREATE TABLE u(a INTEGER UNIQUE); INSERT INTO u VALUES(2),(4);
CREATE TABLE r(a INTEGER UNIQUE); INSERT INTO r VALUES(2),(3);
CREATE TABLE s(a INTEGER UNIQUE); INSERT INTO s VALUES(1),(2),(3);
SELECT t.a,r.a FROM t LEFT JOIN u ON u.a=t.a {join}
ORDER BY {'t.a' if join.startswith('LEFT') else 'r.a'};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_star_query_with_expensive_dimension_scans(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE f(a,b,c); INSERT INTO f VALUES(1,1,1),(2,2,2);
CREATE TABLE d1(a INTEGER PRIMARY KEY); INSERT INTO d1 VALUES(1),(2);
CREATE TABLE d2(a INTEGER PRIMARY KEY); INSERT INTO d2 VALUES(1),(2);
CREATE TABLE d3(a INTEGER PRIMARY KEY); INSERT INTO d3 VALUES(1),(2);
ANALYZE; UPDATE sqlite_stat1 SET stat='1000000' WHERE tbl<>'f';
UPDATE sqlite_stat1 SET stat='100' WHERE tbl='f'; ANALYZE sqlite_schema;
SELECT count(*) FROM f,d1,d2,d3 WHERE f.a=d1.a AND f.b=d2.a AND f.c=d3.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n")


def test_nocase_index_join_preserves_case_insensitive_matches(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE l(k TEXT); INSERT INTO l VALUES('A'),('b');
CREATE TABLE u(k TEXT COLLATE NOCASE,v INTEGER); INSERT INTO u VALUES('a',1),('B',2);
CREATE INDEX ui ON u(k); ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100 1' WHERE idx='ui'; ANALYZE sqlite_schema;
SELECT l.k,u.v FROM l CROSS JOIN u INDEXED BY ui
WHERE u.k=l.k AND u.v>0 ORDER BY l.k;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "A|1\nb|2\n")


def test_update_from_distinct_view_with_instead_of_trigger(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP+"""
CREATE VIEW v AS SELECT DISTINCT a,b FROM t;
CREATE TRIGGER uv INSTEAD OF UPDATE ON v BEGIN
  UPDATE t SET b=new.b WHERE a=old.a;
END;
UPDATE v SET b=u.b+100 FROM u WHERE v.a=u.a;
SELECT a,b FROM t ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|10\n2|120\n3|30\n")


def test_distinct_recursive_queue_with_multiple_anchor_arms(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
WITH RECURSIVE q(x) AS (
  SELECT 1 UNION SELECT 2
  UNION SELECT x+1 FROM q WHERE x<3
  UNION SELECT x+2 FROM q WHERE x<3 ORDER BY 1
) SELECT x FROM q;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n2\n3\n4\n")


def test_recursive_cte_in_view_distinguishes_explicit_schema(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE q(x); INSERT INTO q VALUES(2),(3);
CREATE VIEW v AS WITH RECURSIVE q(x) AS (
  VALUES(1) UNION ALL SELECT x FROM main.q
) SELECT x FROM q;
SELECT x FROM v ORDER BY x;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n2\n3\n")


@pytest.mark.parametrize("mode", [0,1,2,3])
def test_virtual_two_in_loops_read_integer_primary_keys(run_cli, probe_extension, mode):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE r(x INTEGER PRIMARY KEY); INSERT INTO r VALUES(1),(3);
CREATE TABLE s(y INTEGER PRIMARY KEY); INSERT INTO s VALUES(10),(30);
SELECT a FROM v WHERE a IN (SELECT x FROM r) AND b IN (SELECT y FROM s) ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n3\n")


def test_star_search_with_virtual_tables_that_offer_no_plan(run_cli, probe_extension):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe(105);
CREATE TABLE t(a); INSERT INTO t VALUES(1);
SELECT count(*) FROM t x CROSS JOIN t y,v a,v b,v c;
""")
    assert (result.exit_code, result.stdout) == (1, "")
    assert "no query solution" in result.stderr


@pytest.mark.parametrize("event,ordinal,query,expected", [
    (21,2,"SELECT sum(a) FROM t WHERE EXISTS(SELECT 1 FROM u WHERE t.a=u.a)","2\n"),
    (20,4,"SELECT sum(a) FROM t WHERE EXISTS(SELECT 1 FROM u WHERE t.a=u.a)","2\n"),
    (21,3,"SELECT sum(a) FROM t WHERE EXISTS(SELECT 1 FROM u WHERE t.a=u.a) AND EXISTS(SELECT 1 FROM u WHERE t.b=u.b)","2\n"),
    (21,2,"SELECT sum(a) FROM t FULL JOIN u USING(a) WHERE coalesce(t.b,u.b)>0","10\n"),
])
def test_late_heap_limits_in_exists_and_full_join_codegen(run_cli, query_policy, event, ordinal, query, expected):
    for budget in list(range(0,16385,8))+[1048576]:
        result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                         f".bail on\n.load {query_policy}\n"+SETUP+
                         f"SELECT arm_policy({event},{ordinal},{budget});\n{query};\n")
        if result.exit_code == 0:
            assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected), budget
        else:
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, budget
