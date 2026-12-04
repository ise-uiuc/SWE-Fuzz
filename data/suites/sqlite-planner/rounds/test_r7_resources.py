"""Budgeted compilation of wide indexes, views, and SELECT rewrites."""
import pytest

from test_r6_resources import query_policy


COLS = ",".join(f"c{i}" for i in range(9))
TYPED_COLS = ",".join(f"c{i} INTEGER" for i in range(9))
SETUP = f"""
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a); CREATE INDEX ub ON u(b);
CREATE TABLE wide({TYPED_COLS},s TEXT);
INSERT INTO wide VALUES({','.join(['1']*9)},'xa'),({','.join(['2']*9)},'xb'),({','.join(['3']*9)},'yc');
CREATE TABLE keyed({TYPED_COLS},s TEXT);
INSERT INTO keyed SELECT * FROM wide;
CREATE INDEX ki ON keyed({','.join(f'c{i}' for i in range(7))},s COLLATE NOCASE,c7,c8);
CREATE VIEW v AS SELECT a,b,c FROM t UNION ALL SELECT a,b,c FROM u;
CREATE TABLE strict_t(a INTEGER,b TEXT,c INTEGER) STRICT;
INSERT INTO strict_t VALUES(1,'x',10),(2,'y',20);
CREATE INDEX partial ON strict_t(c) WHERE a=1 AND b=CAST('x' AS TEXT);
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000' WHERE tbl='t';
UPDATE sqlite_stat1 SET stat='1000' WHERE tbl='wide';
ANALYZE sqlite_schema;
"""


CASES = [
    ("SELECT sum(y.c8) FROM t AS x CROSS JOIN wide AS y WHERE "+" AND ".join(f"y.c{i}=x.a" for i in range(9)), "6\n"),
    ("SELECT sum(c8) FROM keyed WHERE "+" AND ".join(f"c{i}=1" for i in range(7))+" AND s LIKE 'x%'", "1\n"),
    ("SELECT sum(t.a) FROM t CROSS JOIN u WHERE (t.a=1 OR t.b=20) AND t.a=u.a", "2\n"),
    ("SELECT sum(a) FROM t WHERE (a,b,c) IN (SELECT a,b,c FROM u ORDER BY c,b)", "2\n"),
    ("SELECT sum(a) FROM (SELECT a FROM t UNION SELECT a FROM u UNION SELECT a+10 FROM t UNION SELECT a+20 FROM u ORDER BY a)", "92\n"),
    ("SELECT count(*) FROM (t FULL JOIN u USING(a))", "4\n"),
    ("WITH q AS MATERIALIZED (SELECT * FROM (t FULL JOIN u USING(a))) SELECT sum(x.a) FROM q x,q y WHERE x.a=y.a", "10\n"),
    ("WITH q AS (SELECT a,b,c FROM v) SELECT sum(x.a) FROM q x JOIN q y ON x.a=y.a", "16\n"),
    ("WITH q AS (SELECT a,b,c FROM v) SELECT sum(a) FROM q WHERE a>1", "11\n"),
    ("SELECT sum(a) FROM (SELECT a FROM t UNION SELECT a FROM u ORDER BY a COLLATE NOCASE)", "10\n"),
    ("SELECT sum(x.a) FROM t x CROSS JOIN (SELECT a FROM t UNION ALL SELECT a FROM u) y WHERE x.a=y.a", "8\n"),
    ("SELECT sum(a) FROM strict_t INDEXED BY partial WHERE a=1 AND b=CAST('x' AS TEXT)", "1\n"),
    ("SELECT sum(x) FROM (SELECT last_value(b) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND CURRENT ROW) x FROM t)", "60\n"),
    ("SELECT sum(x) FROM (SELECT min(b) FILTER(WHERE a>1) OVER () x FROM t)", "60\n"),
    ("SELECT sum(x) FROM (SELECT min(b) FILTER(WHERE a>1) x,c FROM t)", "20\n"),
    ("SELECT sum(x) FROM (SELECT sum(b) x,c FROM t GROUP BY a HAVING a>1)", "50\n"),
    ("WITH RECURSIVE q(x) AS (SELECT a FROM t UNION SELECT a FROM u UNION SELECT x+1 FROM q WHERE x<5 ORDER BY 1 DESC) SELECT sum(x) FROM q", "15\n"),
    ("SELECT sum(a) FROM (SELECT a,b FROM t UNION SELECT a,b FROM u ORDER BY a LIMIT 100)", "10\n"),
    ("SELECT sum(x.a) FROM t x CROSS JOIN (SELECT a FROM t UNION ALL SELECT a FROM u) y WHERE x.a=y.a ORDER BY sum(x.a)", "8\n"),
    ("WITH q AS (SELECT a,b,c FROM v) SELECT sum(x.a) FROM q x JOIN q y ON x.a=y.a ORDER BY sum(x.a)", "16\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("event,ordinal", [(21,1),(20,1),(20,5)])
@pytest.mark.parametrize("budget", list(range(0,32769,64))+[1048576])
def test_late_heap_limits_in_wide_plans_and_select_rewrites(run_cli, query_policy, query, expected, event, ordinal, budget):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                     f".bail on\n.load {query_policy}\n"+SETUP+
                     f"SELECT arm_policy({event},{ordinal},{budget});\n{query};\n")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected)
    else:
        assert result.exit_code == 1
        assert result.stdout == f"{budget}\n"
        assert "out of memory" in result.stderr
