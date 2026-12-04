import pytest


@pytest.mark.parametrize("term", ["r.a IS NULL", "r.id IS NULL", "r.a+0 IS NULL", "r.a IS NOT NULL", "r.a+0 IS NOT NULL"])
@pytest.mark.parametrize("control", ["", "-IndexedExpr", "-SimplifyJoin"])
def test_null_constraints_in_outer_join_with_expression_index(run_cli, term, control):
    # ON terms must preserve unmatched rows even for NOT NULL columns.
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = f"+All {control}\n" if control else ""
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=prefix+f"""
CREATE TABLE l(id INTEGER PRIMARY KEY); INSERT INTO l VALUES(1),(2);
CREATE TABLE r(id INTEGER PRIMARY KEY,a INTEGER NOT NULL);
INSERT INTO r VALUES(1,10),(2,20);
CREATE INDEX ra ON r(a); CREATE INDEX re ON r(a+0); CREATE INDEX ri ON r(id);
SELECT l.id,r.id FROM l LEFT JOIN r ON {term} ORDER BY l.id,r.id;
""")
    rows = "1|1\n1|2\n2|1\n2|2\n" if "NOT NULL" in term else "1|NULL\n2|NULL\n"
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",output+rows)


@pytest.mark.parametrize("index", ["a,a,b,b,c", "a,b,a,c,b", "b,b,a,c,c", "a DESC,a,b DESC,b,c"])
@pytest.mark.parametrize("condition", [
    "(a,b,c) IN (VALUES(1,10,100),(2,20,200))",
    "(a,b) IN (VALUES(1,10),(2,20)) AND c IN (100,200)",
    "a IN (1,2) AND (a,b,c) IN (SELECT a,b,c FROM rhs)",
])
@pytest.mark.parametrize("ordering", ["a,b,c", "b DESC,a,c", "a DESC,b DESC,c"])
def test_repeated_composite_index_columns_for_vector_in(run_cli, index, condition, ordering):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(id INTEGER PRIMARY KEY,a,b,c);
INSERT INTO t VALUES(1,1,10,100),(2,2,20,200),(3,1,10,999);
CREATE TABLE rhs(a,b,c); INSERT INTO rhs VALUES(1,10,100),(2,20,200);
CREATE INDEX ti ON t({index});
SELECT id FROM t INDEXED BY ti WHERE {condition} ORDER BY {ordering};
""")
    expected = "1\n2\n" if ordering=="a,b,c" else "2\n1\n"
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("definition,condition", [
    ("a IS 2 AND b=20", "a IS 2 AND b=20"),
    ("a=CAST(2 AS TEXT)", "a=CAST(2 AS TEXT)"),
    ("a=b", "a=b"),
    ("a+0=2", "a+0=2"),
    ("id=2", "id=2"),
    ("c='y' COLLATE NOCASE", "c='y' COLLATE NOCASE"),
    ("c=CAST('y' AS TEXT)", "c=CAST('y' AS TEXT)"),
])
@pytest.mark.parametrize("strict", [False, True])
def test_partial_index_constant_substitution_guards(run_cli, definition, condition, strict):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,c TEXT){' STRICT' if strict else ''};
INSERT INTO t VALUES(1,1,10,'x'),(2,2,20,'y'),(3,3,30,'z');
CREATE INDEX partial ON t(b) WHERE {definition};
SELECT id,a,b,c FROM t INDEXED BY partial WHERE {condition} ORDER BY id;
""")
    expected = "" if definition=="a=b" else "2|2|20|y\n"
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("estimated_rows", [20000, 20000000])
@pytest.mark.parametrize("join", ["JOIN", "LEFT JOIN"])
def test_bloom_filter_size_bound_and_null_extended_rows(run_cli, estimated_rows, join):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
CREATE TABLE outer_t(k); INSERT INTO outer_t VALUES(1),(2),(3),(999);
CREATE TABLE inner_t(k INTEGER PRIMARY KEY,v TEXT);
INSERT INTO inner_t VALUES(1,'a'),(2,'b'),(3,'c');
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='outer_t';
UPDATE sqlite_stat1 SET stat='{estimated_rows}' WHERE tbl='inner_t';
ANALYZE sqlite_schema;
.eqp on
SELECT outer_t.k,inner_t.v FROM outer_t {join} inner_t ON inner_t.k=outer_t.k AND inner_t.v!='b' ORDER BY outer_t.k;
""")
    assert result.exit_code == 0
    assert result.stderr == ""
    if join=="LEFT JOIN":
        assert "SEARCH inner_t USING INTEGER PRIMARY KEY (rowid=?) LEFT-JOIN" in result.stdout
    else:
        assert "BLOOM FILTER ON inner_t (k=?)" in result.stdout
    expected = "1|a\n2|NULL\n3|c\n999|NULL\n" if join=="LEFT JOIN" else "1|a\n3|c\n"
    assert result.stdout.endswith(expected)


@pytest.mark.parametrize("ordering", ["a,b", "a,b DESC", "a DESC,b", "a,b NULLS LAST", "a DESC,b DESC NULLS FIRST"])
@pytest.mark.parametrize("predicate", ["a IS NULL", "a IS 1", "a IN (NULL,1)", "a=1"])
def test_nullable_unique_index_order_distinctness(run_cli, ordering, predicate):
    values = [(None,1),(None,2),(1,None),(1,3),(2,4)]
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER,payload);
INSERT INTO t VALUES(NULL,1,'x'),(NULL,2,'y'),(1,NULL,'z'),(1,3,'w'),(2,4,'v');
CREATE UNIQUE INDEX ti ON t(a,b);
SELECT a,b FROM t INDEXED BY ti WHERE {predicate} ORDER BY {ordering};
""")
    rows = [row for row in values if row[0] is None] if predicate=="a IS NULL" else [row for row in values if row[0]==1]
    reverse_b = "b DESC" in ordering
    nulls_last = "NULLS LAST" in ordering or (reverse_b and "NULLS FIRST" not in ordering)
    rows.sort(key=lambda row: ((row[1] is None) if nulls_last else (row[1] is not None), -(row[1] or 0) if reverse_b else (row[1] or 0)))
    expected = "".join("|".join("NULL" if v is None else str(v) for v in row)+"\n" for row in rows)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)
