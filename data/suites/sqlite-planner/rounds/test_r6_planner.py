"""Planner edge cases executed as complete scripts in the sqlite3 shell."""
import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a); CREATE INDEX ub ON u(b);
CREATE TABLE s(a INTEGER,b INTEGER);
INSERT INTO s VALUES(2,20),(5,50);
"""


@pytest.mark.parametrize("control", ["", "-All", "-SimplifyJoin", "-OmitOrderBy"])
@pytest.mark.parametrize("query,expected", [
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a=u.a WHERE t.a IS u.a ORDER BY u.a", "2|2\n"),
    ("SELECT t.a,u.a FROM t FULL JOIN u ON t.a=u.a WHERE t.a IS u.a ORDER BY u.a", "2|2\n"),
    ("SELECT t.a,u.a,s.a FROM t RIGHT JOIN u ON t.a=u.a RIGHT JOIN s ON u.a=s.a WHERE u.a>0 ORDER BY s.a", "2|2|2\n"),
    ("SELECT DISTINCT row_number() OVER (ORDER BY a) FROM t ORDER BY row_number() OVER (ORDER BY a)", "1\n2\n3\n"),
    ("SELECT sum(q.a),u.a FROM (SELECT a FROM t ORDER BY a DESC) q CROSS JOIN u GROUP BY u.a ORDER BY u.a", "6|2\n6|4\n"),
    ("SELECT a FROM t WHERE a=1 OR 1>a ORDER BY a", "1\n"),
    ("SELECT a FROM t WHERE a=2 OR 2<a ORDER BY a", "2\n3\n"),
    ("SELECT a FROM t WHERE c GLOB '[xy]*' ORDER BY a", "1\n2\n"),
    ("SELECT a FROM t WHERE c GLOB '[' ORDER BY a", ""),
    ("SELECT c FROM t INDEXED BY ta WHERE likelihood(abs(a)=1,0.01) ORDER BY c", "x\n"),
    ("SELECT c FROM t INDEXED BY ta WHERE likelihood(a>1,0.01) ORDER BY c", "y\nz\n"),
    ("SELECT x.a,y.a FROM (WITH q AS MATERIALIZED (SELECT a FROM t) SELECT a FROM q) x CROSS JOIN (WITH q AS MATERIALIZED (SELECT a FROM u) SELECT a FROM q) y ORDER BY x.a,y.a", "1|2\n1|4\n2|2\n2|4\n3|2\n3|4\n"),
    ("SELECT x.a,y.a FROM (WITH q AS MATERIALIZED (SELECT a FROM t) SELECT a FROM q) x CROSS JOIN (SELECT a FROM u LIMIT 1) y ORDER BY x.a,y.a", "1|2\n2|2\n3|2\n"),
    ("SELECT value FROM generate_series(1,5) WHERE (value,start)=(3,1) LIMIT 1", "3\n"),
    ("SELECT value FROM generate_series(1,5) WHERE (value,start) IS (3,1) LIMIT 1", "3\n"),
    ("SELECT value FROM generate_series(1,5) WHERE (value,start)=(SELECT 3,1) LIMIT 1", "3\n"),
    ("SELECT value FROM generate_series(1,5) WHERE (value,start)=(SELECT 3,1) ORDER BY value DESC LIMIT 1 OFFSET 0", "3\n"),
    ("SELECT value FROM generate_series(1,5) WHERE (value,start) IN (SELECT 3,1 UNION ALL SELECT 4,1) LIMIT 1", "3\n"),
    ("SELECT a,(SELECT sum(u.b) FROM u GROUP BY u.a HAVING t.a>1) FROM t ORDER BY a", "1|NULL\n2|20\n3|20\n"),
    ("SELECT a,(SELECT sum(u.b) FROM u GROUP BY u.a HAVING 0) FROM t ORDER BY a", "1|NULL\n2|NULL\n3|NULL\n"),
])
def test_planner_edge_scripts(run_cli, control, query, expected):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    banner = "" if not control else "-All\n" if control == "-All" else f"+All {control}\n"
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=prefix+SETUP+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banner+expected)


@pytest.mark.parametrize("stat", ["1 1 1", "1000 250 1 noskipscan", "1000 250 1 unordered", "1000 250 1"])
@pytest.mark.parametrize("control", ["", "-SkipScan"])
def test_stat1_flags_and_single_row_estimates(run_cli, stat, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    banner = "+All -SkipScan\n" if control else ""
    result = run_cli("-batch", ":memory:", stdin=prefix+f"""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(1,20),(2,30);
CREATE INDEX ti ON t(a,b); ANALYZE;
UPDATE sqlite_stat1 SET stat='{stat}'; ANALYZE sqlite_schema;
SELECT a,b FROM t INDEXED BY ti WHERE b IN (10,30) ORDER BY a,b;
SELECT count(*) FROM t;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banner+"1|10\n2|30\n3\n")


@pytest.mark.parametrize("size", [255,256,257])
def test_row_value_in_at_term_child_counter_boundary(run_cli, size):
    columns = ",".join(f"c{i}" for i in range(size))
    values = ",".join(str(i) for i in range(size))
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t({columns}); INSERT INTO t VALUES({values});
CREATE INDEX ti ON t(c0,c1);
SELECT c0,c1 FROM t WHERE ({columns}) IN (VALUES({values}));
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "0|1\n")


def test_exists_rewrite_at_maximum_join_size(run_cli):
    sources = ",".join(f"t AS x{i}" for i in range(64))
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a); INSERT INTO t VALUES(7);
SELECT x0.a FROM {sources} WHERE EXISTS(SELECT a FROM t WHERE a=7);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "7\n")


@pytest.mark.parametrize("without_rowid", [False, True])
def test_update_from_ordered_subquery(run_cli, without_rowid):
    suffix = " WITHOUT ROWID" if without_rowid else ""
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER PRIMARY KEY,b){suffix};
INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE TABLE u(a,b); INSERT INTO u VALUES(1,100),(2,200),(3,300);
UPDATE t SET b=q.b FROM (SELECT a,b FROM u ORDER BY b DESC) q WHERE t.a=q.a;
SELECT a,b FROM t ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1|100\n2|200\n3|300\n")
