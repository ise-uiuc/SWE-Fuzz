import pytest


SETUP = """
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b TEXT COLLATE NOCASE,c INTEGER NOT NULL);
INSERT INTO t VALUES(1,1,'x',10),(2,2,'Y',20),(3,3,'z',30),(4,NULL,NULL,40);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE INDEX tx ON t(a+1); CREATE INDEX tcx ON t(c+1);
CREATE TABLE u(a INTEGER,b TEXT,c INTEGER);
INSERT INTO u VALUES(1,'1',10),(2,'2',20),(4,'4',40);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT id FROM t WHERE a+1=2 OR c+1=21 ORDER BY id", "1\n2\n"),
    ("SELECT id FROM t WHERE b='X' COLLATE NOCASE OR b='Y' COLLATE BINARY ORDER BY id", "1\n2\n"),
    ("SELECT id FROM t WHERE 'X'=b COLLATE NOCASE OR 'z'=b COLLATE BINARY ORDER BY id", "1\n3\n"),
    ("SELECT t.id FROM t,u WHERE t.a=u.b OR t.a=u.a ORDER BY t.id", "1\n2\n"),
    ("SELECT id FROM t WHERE (a<2 AND c=10) OR (a=2 AND c=20) ORDER BY id", "1\n2\n"),
    ("SELECT id FROM t WHERE (a>2 AND c=30) OR (a=2 AND c=20) ORDER BY id", "2\n3\n"),
    ("SELECT id FROM t WHERE (a<2 AND c=10) OR (2=a AND c=20) ORDER BY id", "1\n2\n"),
    ("SELECT t.id FROM t NOT INDEXED CROSS JOIN u WHERE t.a=u.a AND u.a IN (1,2) ORDER BY t.id", "1\n2\n"),
    ("SELECT t.id FROM t NOT INDEXED CROSS JOIN u WHERE t.a=u.a AND u.a=2 ORDER BY t.id", "2\n"),
    ("SELECT t.id FROM t NOT INDEXED CROSS JOIN u WHERE t.a IS u.a AND u.a IS 2 ORDER BY t.id", "2\n"),
    ("SELECT t.id FROM t NOT INDEXED CROSS JOIN u WHERE t.a=u.a AND u.a IN (SELECT a FROM u WHERE a<3) ORDER BY t.id", "1\n2\n"),
    ("SELECT t.id FROM t NOT INDEXED CROSS JOIN u WHERE t.a=u.a AND (u.a,u.c) IN (SELECT a,c FROM u) ORDER BY t.id", "1\n2\n"),
    ("SELECT t.id FROM t NOT INDEXED CROSS JOIN u WHERE t.a=u.a AND u.a=2 COLLATE NOCASE ORDER BY t.id", "2\n"),
    ("SELECT t.id,u.a FROM t LEFT JOIN u ON t.c IS NULL ORDER BY t.id", "1|NULL\n2|NULL\n3|NULL\n4|NULL\n"),
    ("SELECT t.id,u.a FROM t LEFT JOIN u ON t.c=u.c ORDER BY t.id,u.a NULLS LAST", "1|1\n2|2\n3|NULL\n4|4\n"),
    ("SELECT t.id,u.a FROM u LEFT JOIN t INDEXED BY ta ON u.a=t.a ORDER BY u.a,t.a NULLS LAST", "1|1\n2|2\nNULL|4\n"),
    ("SELECT t.id,u.a FROM u LEFT JOIN t INDEXED BY ta ON u.a>=t.a ORDER BY u.a,t.a NULLS LAST", "1|1\n1|2\n2|2\n1|4\n2|4\n3|4\n"),
    ("SELECT * FROM (SELECT 1 AS a UNION ALL SELECT 3) q RIGHT JOIN u USING(a) ORDER BY a", "1|1|10\n2|2|20\n4|4|40\n"),
    ("SELECT count(*) FROM t NATURAL LEFT OUTER JOIN u", "4\n"),
    ("SELECT t.id FROM t LEFT JOIN u ON u.a=t.a WHERE t.a IS NULL OR u.a IS NULL ORDER BY t.id", "3\n4\n"),
])
@pytest.mark.parametrize("control", ["", ".testctrl optimizations -PropagateConst\n", ".testctrl optimizations -SimplifyJoin\n"])
def test_where_term_equivalence_and_or_collations(run_cli, query, expected, control):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=control + SETUP + query + ";")
    prefix = control.replace(".testctrl optimizations ", "+All ")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",prefix + expected)


@pytest.mark.parametrize("query,message", [
    ("SELECT * FROM t NATURAL JOIN u ON 1", "a NATURAL join may not have an ON or USING clause"),
    ("SELECT * FROM t NATURAL JOIN u USING(a)", "a NATURAL join may not have an ON or USING clause"),
    ("SELECT * FROM t JOIN u USING(missing)", "cannot join using column missing - column not present in both tables"),
    ("SELECT * FROM t JOIN u USING(id)", "cannot join using column id - column not present in both tables"),
])
def test_join_clause_validation(run_cli, query, message):
    result = run_cli("-batch", ":memory:", stdin=SETUP + query + ";")
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize("partial,where,expected", [
    ("'x'=b", "'x'=b", None),
    ("id=1", "id=1", "1\nx\n"),
    ("a IS 1", "a IS 1", "1\nx\n"),
    ("a=c", "a=c", ""),
    ("a=CAST('1' AS TEXT)", "a=CAST('1' AS TEXT)", "1\nx\n"),
    ("b='X' COLLATE NOCASE", "b='X' COLLATE NOCASE", "1\nx\n"),
    ("a=1 AND c>0", "a=1 AND c>0", "1\nx\n"),
])
def test_partial_index_expression_substitution(run_cli, partial, where, expected):
    sql = SETUP + f"CREATE INDEX partial ON t(c) WHERE {partial};\nSELECT id FROM t INDEXED BY partial WHERE {where} ORDER BY id; SELECT b FROM t INDEXED BY partial WHERE {where} ORDER BY id;"
    result = run_cli("-batch", ":memory:", stdin=sql)
    if expected is None:
        assert result.exit_code == 1
        assert "no query solution" in result.stderr
    else:
        assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("analyze", [False,True])
def test_or_plans_with_four_different_join_dependencies(run_cli, analyze):
    sql = """
CREATE TABLE t(a,b,c,d);
INSERT INTO t VALUES(1,1,1,1),(2,2,2,2);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE INDEX tc ON t(c); CREATE INDEX td ON t(d);
"""
    if analyze:
        sql += "ANALYZE; UPDATE sqlite_stat1 SET stat='1000000 10'; ANALYZE sqlite_schema;"
    sql += """
SELECT count(*) FROM t AS t0,t AS t1,t AS t2,t AS t3,t AS t4
WHERE t0.a=t1.a OR t0.b=t2.b OR t0.c=t3.c OR t0.d=t4.d;
SELECT count(*) FROM t AS t0,t AS t1,t AS t2,t AS t3,t AS t4
WHERE (t0.a=t1.a OR t0.b=t2.b OR t0.c=t3.c) AND t0.d=t4.d;
"""
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","30\n14\n")
