"""SQL-visible boundary cases in compound, window and index rewrites."""
import pytest


SETUP = """
CREATE TABLE t(a INTEGER,b TEXT,c INTEGER);
INSERT INTO t VALUES(1,'x',10),(2,'y',20),(3,'z',30);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE TABLE u(a INTEGER,b TEXT,c INTEGER);
INSERT INTO u VALUES(2,'y',20),(4,'w',40);
CREATE INDEX ua ON u(a); CREATE INDEX ub ON u(b);
CREATE TABLE wr(a INTEGER PRIMARY KEY,b TEXT) WITHOUT ROWID;
INSERT INTO wr VALUES(1,'z'),(2,NULL),(3,'a');
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM t UNION ALL SELECT a FROM (SELECT a FROM u UNION ALL SELECT a+10 FROM t) ORDER BY a", "1\n2\n2\n3\n4\n11\n12\n13\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM (SELECT a FROM u UNION ALL SELECT a+10 FROM t) LIMIT 5 OFFSET 2", "3\n2\n4\n11\n12\n"),
    ("SELECT a FROM t UNION SELECT a FROM (SELECT a FROM u UNION ALL SELECT a+10 FROM t) ORDER BY a COLLATE NOCASE", "1\n2\n3\n4\n11\n12\n13\n"),
    ("SELECT row_number() OVER (ORDER BY a),a FROM t UNION SELECT 0,0 ORDER BY 2 COLLATE NOCASE", "0|0\n1|1\n2|2\n3|3\n"),
    ("SELECT DISTINCT row_number() OVER (ORDER BY a) AS n FROM t ORDER BY n", "1\n2\n3\n"),
    ("SELECT DISTINCT count(*) OVER (PARTITION BY a%2) AS n FROM t ORDER BY n", "1\n2\n"),
    ("SELECT DISTINCT count(*) OVER (PARTITION BY a%2) AS n FROM t ORDER BY n DESC", "2\n1\n"),
    ("SELECT b FROM wr WHERE a IN (1,2,3) ORDER BY b NULLS LAST LIMIT 3", "a\nz\nNULL\n"),
    ("SELECT b FROM wr WHERE a IN (1,2,3) ORDER BY b DESC NULLS FIRST LIMIT 3", "NULL\nz\na\n"),
    ("SELECT u.a FROM t RIGHT JOIN u INDEXED BY ua ON t.a=u.a WHERE (u.a,u.c)=(4,40)", "4\n"),
    ("SELECT u.a FROM t RIGHT JOIN u ON t.a=u.a WHERE (u.a,u.c) IN (SELECT a,c FROM u) ORDER BY u.a", "2\n4\n"),
    ("SELECT sum(a),min(c) FILTER(WHERE a>9),b FROM t", "6|NULL|x\n"),
    ("SELECT min(c) FILTER(WHERE a>9),max(a) FILTER(WHERE a>9),b FROM t", "NULL|NULL|x\n"),
    ("SELECT a,(SELECT sum(q.c) FROM (SELECT c FROM t) q WHERE q.c<=t.c) FROM t ORDER BY a", "1|10\n2|30\n3|60\n"),
    ("WITH q AS MATERIALIZED (SELECT * FROM (t FULL JOIN u USING(a))) SELECT q.a,q.c FROM q WHERE q.a=4", "4|NULL\n"),
    ("SELECT DISTINCT t.a FROM t LEFT JOIN u ON t.a=u.a JOIN wr ON wr.a=t.a RIGHT JOIN wr r ON r.a=t.a ORDER BY t.a", "1\n2\n3\n"),
    ("WITH RECURSIVE q(a) AS (SELECT 1 UNION ALL SELECT main.q.a+1 FROM main.q WHERE a<3) SELECT a FROM q ORDER BY a", "1\n3\n"),
])
@pytest.mark.parametrize("control", ["", "-All"])
def test_compound_and_outer_join_rewrite_boundaries(run_cli, query, expected, control):
    prefix = ".testctrl optimizations -All\n" if control else ""
    # An explicitly qualified table name must not bind to a same-named CTE.
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=
                     prefix+SETUP+"CREATE TABLE q(a); INSERT INTO q VALUES(2);\n"+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", ("-All\n" if control else "")+expected,
    )


@pytest.mark.parametrize("encoding,prefix", [
    ("UTF-8", "BF"), ("UTF-8", "BFBF"), ("UTF-8", "DFBF"),
    ("UTF-8", "EFBFBF"), ("UTF-8", "F48FBFBF"),
    ("UTF-16le", "FF07"), ("UTF-16le", "FFFF"), ("UTF-16le", "FFDBFFDF"),
])
def test_like_parameter_prefix_with_trailing_continuation_bytes(run_cli, prefix, encoding):
    suffix = "00" if encoding == "UTF-16le" else ""
    result = run_cli("-batch", ":memory:", stdin=f"""
PRAGMA encoding='{encoding}';
CREATE TABLE t(s TEXT); CREATE INDEX ti ON t(s COLLATE NOCASE);
INSERT INTO t VALUES(CAST(X'{prefix}61{suffix}' AS TEXT)),('no');
.parameter init
.parameter set @pattern "CAST(X'{prefix}25{suffix}' AS TEXT)"
SELECT count(*) FROM t WHERE s LIKE @pattern;
SELECT count(*) FROM t NOT INDEXED WHERE s LIKE @pattern;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n1\n")
