import pytest

from test_r1_planner import CASES as PLANNER_CASES
from test_r1_select_rewrites import CASES as SELECT_CASES, SETUP


NAMES = ["QueryFlattener","WindowFunc","GroupByOrder","JoinMiss","DistinctOpt",
         "CoverIdxScan","OrderByIdxJoin","Transitive","OmitNoopJoin","CountOfView",
         "PushDown","SimplifyJoin","SkipScan","PropagateConst","MinMaxOpt","SeekScan",
         "OmitOrderBy","BloomFilter","BalancedMerge","ReleaseReg","FlttnUnionAll",
         "IndexedExpr","Coroutines","NullUnusedCols","OnePass","OrderBySubq",
         "StarQuery","ExistsToJoin","UnionLimit"]


@pytest.mark.parametrize("name", NAMES)
def test_individual_optimization_controls(run_cli, name):
    cases = PLANNER_CASES + SELECT_CASES
    sql = f".testctrl optimizations -{name}\n" + SETUP + "\n".join(query+";" for query,_ in cases)
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",f"+All -{name}\n"+"".join(expected for _,expected in cases))


def test_analyzed_distinct_skips_and_seekscan(run_cli):
    sql = """
CREATE TABLE s(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,c INTEGER);
WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<5000)
INSERT INTO s SELECT x,x%4,x,x%10 FROM q;
CREATE INDEX si ON s(a,b,c);
CREATE INDEX duplicate ON s(a,b,b);
ANALYZE;
SELECT DISTINCT a FROM s INDEXED BY si;
SELECT DISTINCT a FROM s INDEXED BY si ORDER BY a+0 DESC;
SELECT a,count(DISTINCT b) FROM s GROUP BY a ORDER BY a;
SELECT id FROM s INDEXED BY duplicate WHERE (a,b) IN (VALUES(1,4997),(3,4999)) ORDER BY id;
"""
    dense_in = ",".join(str(i) for i in range(4500,5001))
    sql += f"SELECT id FROM s INDEXED BY si WHERE a=1 AND b IN ({dense_in}) AND c>5 ORDER BY id;"
    sql += f"SELECT id FROM s INDEXED BY si WHERE a=1 AND b IN ({dense_in}) ORDER BY id;"
    expected = "0\n1\n2\n3\n3\n2\n1\n0\n0|1250\n1|1250\n2|1250\n3|1250\n4997\n4999\n"
    expected += "".join(f"{i}\n" for i in range(4500,5001) if i%4==1 and i%10>5)
    expected += "".join(f"{i}\n" for i in range(4500,5001) if i%4==1)
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


@pytest.mark.parametrize("stat", ["100 1","100 1 unordered","100 1 noskipscan"])
def test_manual_statistics_and_reopen(run_cli, tmp_path, stat):
    database = tmp_path / "stats.db"
    sql = """
CREATE TABLE t(id INTEGER PRIMARY KEY,a,b);
INSERT INTO t VALUES(1,3,10),(2,1,20),(3,2,30);
CREATE INDEX ti ON t(a);
ANALYZE;
""" + f"UPDATE sqlite_stat1 SET stat='{stat}' WHERE idx='ti'; ANALYZE sqlite_schema; SELECT id FROM t ORDER BY a;"
    r = run_cli("-batch", str(database), stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","2\n3\n1\n")
    r = run_cli("-batch", str(database), stdin="PRAGMA optimize; SELECT id FROM t WHERE a BETWEEN 1 AND 2 ORDER BY a;")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","2\n3\n")


def test_dbpage_all_attached_schemas(run_cli, tmp_path):
    other = tmp_path / "other.db"
    sql = f"""
PRAGMA page_size=4096;
CREATE TABLE t(x);
ATTACH '{other}' AS other;
CREATE TABLE other.u(y);
SELECT pgno,length(data) FROM sqlite_dbpage WHERE schema='main' ORDER BY pgno;
SELECT pgno,length(data) FROM sqlite_dbpage WHERE schema='other' ORDER BY pgno;
SELECT name FROM other.sqlite_schema ORDER BY name;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|4096\n2|4096\n1|4096\n2|4096\nu\n")


def test_wide_order_and_covering_indexes(run_cli):
    columns = ",".join(f"c{i} INTEGER" for i in range(70))
    values = ",".join(str(i) for i in range(70))
    sql = f"CREATE TABLE t({columns}); INSERT INTO t VALUES({values}); CREATE INDEX ti ON t(c0,c69);"
    order = ",".join(f"c{i}" for i in range(70))
    sql += f"SELECT c69 FROM t ORDER BY {order}; SELECT c0,c69 FROM t INDEXED BY ti; SELECT c0,c68 FROM t INDEXED BY ti;"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","69\n0|69\n0|68\n")


@pytest.mark.parametrize("sql,message", [
    ("CREATE VIEW bad(a,b) AS SELECT 1; SELECT * FROM bad;", "expected 2 columns for 'bad' but got 1"),
    (".dbconfig enable_view 0\nSELECT * FROM v;", 'access to view "v" prohibited'),
    ("CREATE VIEW pages AS SELECT * FROM sqlite_dbpage; PRAGMA trusted_schema=OFF; SELECT * FROM pages;", "unsafe use of virtual table \"sqlite_dbpage\""),
])
def test_view_planner_validation(run_cli, sql, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP + sql)
    assert r.exit_code == 1
    assert message in r.stderr
