import pytest


@pytest.mark.parametrize("wide", [False,True])
def test_without_rowid_automatic_covering_index(run_cli, wide):
    if wide:
        columns = ",".join(f"c{i} INTEGER" for i in range(70))
        rows = ",".join("(" + ",".join(str(i+k*100) for i in range(70)) + ")" for k in range(3))
        definition = f"{columns},PRIMARY KEY(c0,c69)"
        key, result = "c1", "c69"
        expected = "1|69\n101|169\n"
    else:
        definition = "a INTEGER,b INTEGER,c INTEGER,PRIMARY KEY(a,c)"
        rows = "(1,1,69),(2,101,169),(3,201,269)"
        key, result = "b", "c"
        expected = "1|69\n101|169\n"
    sql = f"""
CREATE TABLE w({definition}) WITHOUT ROWID;
INSERT INTO w VALUES{rows};
CREATE TABLE keys(k); INSERT INTO keys VALUES(1),(101),(999);
.eqp on
SELECT k,{result} FROM keys CROSS JOIN w WHERE w.{key}=k ORDER BY k;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert "USING AUTOMATIC COVERING INDEX" in r.stdout
    assert r.stdout.endswith(expected)


def test_nocase_automatic_index_avoids_binary_bloom_filter(run_cli):
    sql = """
CREATE TABLE l(a TEXT); INSERT INTO l VALUES('x'),('Y'),('z');
CREATE TABLE r(a TEXT COLLATE NOCASE,b); INSERT INTO r VALUES('X',1),('y',2);
.eqp on
SELECT l.a,r.b FROM l CROSS JOIN r WHERE r.a=l.a ORDER BY l.a;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert "USING AUTOMATIC COVERING INDEX (a=?)" in r.stdout
    assert "BLOOM FILTER" not in r.stdout
    assert r.stdout.endswith("Y|2\nx|1\n")


@pytest.mark.parametrize("index", ["ab", "mixed", "expr", "nocase"])
@pytest.mark.parametrize("condition,expected", [
    ("(a,b)>(1,15)", "2|20\n3|30\n"),
    ("(a,b)<(3,35)", "1|10\n2|20\n3|30\n"),
    ("(a,b)>(SELECT x,y FROM rhs)", "2|20\n3|30\n"),
    ("(a,b+1)>(1,15)", "2|20\n3|30\n"),
    ("(a,b COLLATE NOCASE)>(1,15)", "2|20\n3|30\n"),
])
def test_vector_range_index_prefixes(run_cli, index, condition, expected):
    sql = f"""
CREATE TABLE t(a INTEGER,b INTEGER);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE INDEX ab ON t(a,b);
CREATE INDEX mixed ON t(a ASC,b DESC);
CREATE INDEX expr ON t(a,b+1);
CREATE INDEX nocase ON t(a,b COLLATE NOCASE);
CREATE TABLE rhs(x TEXT,y TEXT); INSERT INTO rhs VALUES('1','15');
SELECT a,b FROM t INDEXED BY {index} WHERE {condition} ORDER BY a;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_minimum_across_in_loops(run_cli):
    sql = """
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(1,30),(2,5),(2,20),(3,99);
CREATE INDEX ab ON t(a,b);
SELECT min(b) FROM t WHERE a IN (1,2);
SELECT max(b) FROM t WHERE a IN (1,2);
CREATE TABLE u(k); INSERT INTO u VALUES(1),(2);
SELECT min(b) FROM u CROSS JOIN t WHERE a=k AND a IN (1,2);
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","5\n30\n5\n")


def test_unique_expression_index_order_distinctness(run_cli):
    sql = """
CREATE TABLE t(a TEXT NOT NULL,b INTEGER NOT NULL);
INSERT INTO t VALUES('x',1),('yy',2),('zzz',3);
CREATE UNIQUE INDEX expression ON t(length(a));
CREATE TABLE u(b); INSERT INTO u VALUES(2),(1);
SELECT length(a),u.b FROM t INDEXED BY expression CROSS JOIN u ORDER BY length(a),u.b;
SELECT DISTINCT length(a) FROM t INDEXED BY expression ORDER BY length(a);
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|1\n1|2\n2|1\n2|2\n3|1\n3|2\n1\n2\n3\n")


def test_altered_without_rowid_table_in_and_null_sort_limit(run_cli):
    sql = """
CREATE TABLE w(a INTEGER PRIMARY KEY,b) WITHOUT ROWID;
INSERT INTO w VALUES(1,'x');
ALTER TABLE w ADD COLUMN c INTEGER DEFAULT 7;
INSERT INTO w VALUES(2,'y',NULL),(3,'z',4);
SELECT a,c FROM w WHERE a IN (1,2,3) ORDER BY c NULLS LAST LIMIT 2;
SELECT a,c FROM w WHERE a IN (1,2,3) ORDER BY c DESC NULLS FIRST LIMIT 2;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","3|4\n1|7\n2|NULL\n1|7\n")
