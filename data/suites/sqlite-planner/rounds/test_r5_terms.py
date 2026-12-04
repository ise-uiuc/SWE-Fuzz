import pytest


@pytest.mark.parametrize("control", ["", "-PropagateConst", "-Transitive", "-All"])
@pytest.mark.parametrize("condition,expected", [
    ("a=1 AND abs(a)>0", "1\n"),
    ("a=1 AND a IS c", "1\n"),
    ("a=1 AND c IS a", "1\n"),
    ("a=1 AND b=a", ""),
    ("a=1 AND a=b", ""),
    ("a=1 AND coalesce(a,0)=1", "1\n"),
    ("a=1 AND a IN (1,2)", "1\n"),
    ("c=d AND c=1 AND a=c", "1\n"),
    ("b=c AND c=1 AND a=b", ""),
    ("(a,c)=(c,d) AND c=1", "1\n"),
])
def test_affinity_sensitive_constant_propagation(run_cli, control, condition, expected):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    banner = "" if not control else "-All\n" if control=="-All" else f"+All {control}\n"
    result = run_cli("-batch", ":memory:", stdin=prefix+f"""
CREATE TABLE t(id INTEGER PRIMARY KEY,a BLOB,b TEXT,c INTEGER,d REAL);
INSERT INTO t VALUES(1,1,'1',1,1),(2,2,'2',2,2),(3,x'31','1',1,1),(4,NULL,'1',1,1);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b); CREATE INDEX tc ON t(c);
SELECT id FROM t WHERE {condition} ORDER BY id;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", banner+expected)


def test_descending_upper_bound_stops_before_nulls(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(id INTEGER PRIMARY KEY,b INTEGER);
INSERT INTO t VALUES(1,10),(2,20),(3,30),(4,NULL),(5,50);
CREATE INDEX td ON t(b DESC);
SELECT id FROM t INDEXED BY td WHERE b<40 ORDER BY b DESC;
SELECT id FROM t INDEXED BY td WHERE b<=30 ORDER BY b DESC;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "3\n2\n1\n3\n2\n1\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT a,b FROM t WHERE a=1 AND b=2", "1|2\n"),
    ("SELECT DISTINCT a,b FROM t WHERE a=1 AND b=2", "1|2\n"),
    ("SELECT a,b FROM t WHERE a IS 1 AND b IS 2", "1|2\n"),
    ("SELECT min(b) FROM t WHERE a=1", "2\n"),
])
def test_without_rowid_key_with_no_payload_columns(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin="CREATE TABLE t(a,b,PRIMARY KEY(a,b)) WITHOUT ROWID; INSERT INTO t VALUES(1,2),(1,3),(2,4);"+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)
