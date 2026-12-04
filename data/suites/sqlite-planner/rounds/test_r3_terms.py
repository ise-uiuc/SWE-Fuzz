import pytest


SETUP = """
CREATE TABLE t(id INTEGER PRIMARY KEY,a TEXT COLLATE NOCASE,b TEXT,c INTEGER NOT NULL);
INSERT INTO t VALUES(1,'x','X',10),(2,'y','Y',20),(3,'z','Z',30),(4,NULL,NULL,40);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b); CREATE INDEX tc ON t(c);
CREATE INDEX te ON t(lower(a));
CREATE TABLE u(k TEXT,v INTEGER); INSERT INTO u VALUES('X',10),('Y',20),('q',40);
"""


@pytest.mark.parametrize("where,expected", [
    ("a='X' COLLATE BINARY OR a='y' COLLATE NOCASE", "2\n"),
    ("'X' COLLATE NOCASE=a OR 'y' COLLATE NOCASE=a", "1\n2\n"),
    ("b='x' COLLATE NOCASE OR b='Y' COLLATE NOCASE", "1\n2\n"),
    ("a='X' COLLATE NOCASE OR a='y' COLLATE BINARY", "1\n2\n"),
    ("a=lower(b) OR a=upper(b)", "1\n2\n3\n"),
    ("lower(a)='x' OR lower(a)='y'", "1\n2\n"),
    ("lower(a)='x' OR upper(a)='Y'", "1\n2\n"),
    ("(a IS NULL AND c=40) OR (a='x' AND c=10)", "1\n4\n"),
    ("(a IS NOT NULL AND c=40) OR (a='x' AND c=10)", "1\n"),
    ("(a='x' AND c<20) OR (a='y' AND 20>c)", "1\n"),
    ("(a='x' AND c<20) OR (a='y' AND c=20)", "1\n2\n"),
    ("(a='x' AND c>20) OR (a='y' AND c=20)", "2\n"),
    ("(a='x' AND c<20) OR (a='y' AND c>20)", "1\n"),
    ("(a='x' AND c<20) OR (a='y' AND c<30)", "1\n2\n"),
    ("c IS NULL", ""),
    ("c+1 IS NULL", ""),
    ("c IS NOT NULL OR a IS NULL", "1\n2\n3\n4\n"),
])
@pytest.mark.parametrize("control", ["", "-PropagateConst", "-Transitive"])
def test_or_conversion_and_disjuncts(run_cli, where, expected, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = f"+All {control}\n" if control else ""
    r = run_cli("-batch", ":memory:", stdin=prefix+SETUP+f"SELECT id FROM t WHERE {where} ORDER BY id;")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",output+expected)


@pytest.mark.parametrize("ordering", ["u.k COLLATE BINARY,t.id", "u.k COLLATE NOCASE,t.id"])
def test_equated_order_columns_with_collation_conversion(run_cli, ordering):
    r = run_cli("-batch", ":memory:", stdin=SETUP+f"SELECT t.id,u.k FROM t CROSS JOIN u WHERE t.a=u.k ORDER BY {ordering};")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|X\n2|Y\n")


@pytest.mark.parametrize("where,expected", [
    ("t.a=u.k OR u.k=t.a", "1|X\n2|Y\n"),
    ("t.a=u.k OR u.k=t.b", "1|X\n2|Y\n"),
    ("t.a=u.k OR t.b=u.k", "1|X\n2|Y\n"),
    ("t.a=u.k OR u.k=lower(t.b)", "1|X\n2|Y\n"),
    ("t.a=u.k OR t.a=u.k OR u.k=t.a", "1|X\n2|Y\n"),
    ("t.c=u.v OR u.v=t.c", "1|X\n2|Y\n4|q\n"),
    ("u.k=t.a OR u.k=t.a", ""),
    ("u.k=t.a OR u.k=lower(t.a)", ""),
])
def test_or_commuted_implicit_collations(run_cli, where, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP+f"SELECT t.id,u.k FROM t,u WHERE {where} ORDER BY t.id,u.k;")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_without_rowid_added_column_null_sort(run_cli):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="""
CREATE TABLE w(k INTEGER PRIMARY KEY) WITHOUT ROWID;
INSERT INTO w VALUES(1);
ALTER TABLE w ADD COLUMN v TEXT;
INSERT INTO w VALUES(2,'x'),(3,'y');
SELECT k,v FROM w INDEXED BY sqlite_autoindex_w_1 WHERE k=1 ORDER BY v NULLS LAST;
SELECT k,v FROM w INDEXED BY sqlite_autoindex_w_1 ORDER BY k,v NULLS LAST;
""")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|NULL\n1|NULL\n2|x\n3|y\n")
