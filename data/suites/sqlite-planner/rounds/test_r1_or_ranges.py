import json

import pytest

from test_r1_windows import SETUP as WINDOW_SETUP, ROWS


SETUP = """
CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,payload TEXT);
WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<1000)
INSERT INTO t SELECT x,x%100,x%97,'v'||x FROM q;
CREATE INDEX ta ON t(a);
CREATE INDEX tb ON t(b);
CREATE TABLE w(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,payload TEXT) WITHOUT ROWID;
INSERT INTO w SELECT * FROM t;
CREATE INDEX wa ON w(a);
CREATE INDEX wb ON w(b);
CREATE TABLE r(k INTEGER PRIMARY KEY);
INSERT INTO r VALUES(1),(2),(9999);
ANALYZE;
"""
CASES = [
    ("a=1 OR b=2", lambda i: i%100==1 or i%97==2),
    ("(a=1 OR b=2) AND id>500", lambda i: (i%100==1 or i%97==2) and i>500),
    ("(a=1 AND b>2) OR (b=2 AND a>1)", lambda i: (i%100==1 and i%97>2) or (i%97==2 and i%100>1)),
    ("(a=1 OR b=2) AND a<10 AND b<50", lambda i: (i%100==1 or i%97==2) and i%100<10 and i%97<50),
    ("a=1 OR b=2 OR id=800", lambda i: i%100==1 or i%97==2 or i==800),
    ("(a>90 AND b=2) OR (a>95 AND b=3)", lambda i: (i%100>90 and i%97==2) or (i%100>95 and i%97==3)),
]


@pytest.mark.parametrize("where,predicate", CASES)
@pytest.mark.parametrize("table", ["t","w"])
def test_multiple_index_or_loops(run_cli, where, predicate, table):
    r = run_cli("-batch", ":memory:", stdin=SETUP + f".eqp on\nSELECT id,payload FROM {table} WHERE {where} ORDER BY id;")
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert "MULTI-INDEX OR" in r.stdout
    results = "".join(line for line in r.stdout.splitlines(keepends=True)
                      if line != "QUERY PLAN\n" and not line.startswith(("|", "`", " ")))
    assert results == "".join(f"{i}|v{i}\n" for i in range(1,1001) if predicate(i))


@pytest.mark.parametrize("where,ids", [
    ("id>995", [996,997,998,999,1000]),
    ("id>=998 AND id<1000", [998,999]),
    ("id<=3", [1,2,3]),
    ("id>1 AND id<=3", [2,3]),
    ("(id,a)>(998,98) AND (id,a)<=(1000,0)", [999,1000]),
    ("(id,a)>=(998,99) AND (id,a)<(1000,1)", [999,1000]),
    ("id>NULL", []),
])
@pytest.mark.parametrize("descending", [False,True])
def test_rowid_scalar_and_vector_ranges(run_cli, where, ids, descending):
    r = run_cli("-batch", ":memory:", stdin=SETUP + f"SELECT id FROM t NOT INDEXED WHERE {where} ORDER BY id {'DESC' if descending else 'ASC'};")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","".join(f"{i}\n" for i in (list(reversed(ids)) if descending else ids)))


def test_or_in_join_and_without_rowid_right_join(run_cli):
    sql = SETUP + """
SELECT t.id,r.k FROM t JOIN r ON (t.a=r.k OR t.b=r.k) WHERE t.id<10 ORDER BY t.id,r.k;
SELECT t.id,w.id FROM t RIGHT JOIN w ON w.id=t.id AND t.id<3 WHERE w.id<=4 ORDER BY w.id;
SELECT t.id,w.id FROM t FULL JOIN w ON w.id=t.id AND t.id<3 WHERE w.id<=4 ORDER BY w.id;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|1\n2|2\n1|1\n2|2\nNULL|3\nNULL|4\n1|1\n2|2\nNULL|3\nNULL|4\n")


@pytest.mark.parametrize("nulls", ["ASC NULLS LAST","DESC NULLS FIRST"])
def test_index_null_order_two_passes(run_cli, nulls):
    sql = "CREATE TABLE t(id INTEGER PRIMARY KEY,a); INSERT INTO t VALUES(1,NULL),(2,1),(3,2),(4,NULL); CREATE INDEX ti ON t(a);"
    sql += f"SELECT id FROM t INDEXED BY ti ORDER BY a {nulls};"
    expected = "2\n3\n1\n4\n" if nulls.startswith("ASC") else "4\n1\n3\n2\n"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_json_window_expression_arguments(run_cli):
    sql = WINDOW_SETUP + "SELECT id,json_group_array(json_object('v',v)) OVER (ORDER BY id ROWS 1 PRECEDING) FROM t ORDER BY id;"
    expected = ""
    for i,row in enumerate(ROWS):
        values = [{"v":r[3]} for r in ROWS[max(0,i-1):i+1]]
        expected += f"{row[0]}|{json.dumps(values,separators=(',',':'))}\n"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_fts_auxiliary_collation_constraints(run_cli):
    sql = """
CREATE VIRTUAL TABLE docs USING fts4(body);
INSERT INTO docs VALUES('apple apple'),('pear apple');
CREATE VIRTUAL TABLE terms USING fts4aux(docs);
SELECT term,col,documents,occurrences FROM terms WHERE term='apple' ORDER BY col;
SELECT term FROM terms WHERE term='APPLE' COLLATE NOCASE ORDER BY col;
SELECT term,col FROM terms WHERE term>='apple' AND term<'pear' ORDER BY col;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","apple|0|2|3\napple|*|2|3\napple\napple\napple|0\napple|*\n")
