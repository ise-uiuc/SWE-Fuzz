import pytest


def test_eqp_rowid_range_descriptions(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(id INTEGER PRIMARY KEY,a);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
.eqp on
SELECT id FROM t WHERE id BETWEEN 2 AND 3;
SELECT id FROM t WHERE id<3;
SELECT id FROM t WHERE id>1;
""")
    expected = (
        "QUERY PLAN\n`--SEARCH t USING INTEGER PRIMARY KEY (rowid>? AND rowid<?)\n2\n3\n"
        "QUERY PLAN\n`--SEARCH t USING INTEGER PRIMARY KEY (rowid<?)\n1\n2\n"
        "QUERY PLAN\n`--SEARCH t USING INTEGER PRIMARY KEY (rowid>?)\n2\n3\n"
    )
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("control", ["", "-DistinctOpt", "-All"])
def test_distinct_constants_with_and_without_optimization(run_cli, control):
    banner = {"": "", "-DistinctOpt": "+All -DistinctOpt\n", "-All": "-All\n"}[control]
    prefix = f".testctrl optimizations {control}\n" if control else ""
    result = run_cli("-batch", ":memory:", stdin=prefix+"SELECT DISTINCT 1; SELECT DISTINCT 2 WHERE 1;")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banner+"1\n2\n")


@pytest.mark.parametrize("control", ["", "-IndexedExpr", "-All"])
def test_virtual_generated_columns_and_constant_index_expressions(run_cli, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    banner = {"": "", "-IndexedExpr": "+All -IndexedExpr\n", "-All": "-All\n"}[control]
    result = run_cli("-batch", ":memory:", stdin=prefix+"""
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b TEXT,g INTEGER AS (a+1) VIRTUAL);
INSERT INTO t(id,a,b) VALUES(1,10,'a'),(2,20,'b'),(3,30,'c');
CREATE INDEX gi ON t(g); CREATE INDEX ai ON t(a,b); CREATE INDEX xi ON t(1,a+0);
SELECT id,g FROM t INDEXED BY gi WHERE g>10 ORDER BY id;
SELECT a+0 FROM t INDEXED BY xi ORDER BY a+0;
SELECT g,sum(a),max(g) FROM t INDEXED BY gi GROUP BY g ORDER BY g;
SELECT id,sqlite_offset(a) IS NOT NULL,sqlite_offset(b) IS NOT NULL
 FROM t INDEXED BY ai ORDER BY id;
""")
    expected = "1|11\n2|21\n3|31\n10\n20\n30\n11|10|11\n21|20|21\n31|30|31\n1|1|1\n2|1|1\n3|1|1\n"
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banner+expected)


def test_full_column_names_in_the_cli_header(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,g INTEGER AS (a+1) VIRTUAL);
INSERT INTO t(id,a) VALUES(2,20);
PRAGMA full_column_names=ON;
PRAGMA short_column_names=OFF;
.headers on
SELECT t.id,t.a,g FROM t WHERE id=2;
SELECT x.id,x.a FROM t AS x;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "t.id|t.a|t.g\n2|20|21\nt.id|t.a\n2|20\n")
