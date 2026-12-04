import pytest


SETUP = """
CREATE VIRTUAL TABLE boxes USING rtree(id,x0,x1,y0,y1,+label);
INSERT INTO boxes VALUES (1,0,2,0,2,'red'),(2,1,3,2,4,'blue'),(3,5,6,5,6,'green');
CREATE VIRTUAL TABLE docs USING fts4(title,body);
INSERT INTO docs VALUES ('red apple','fruit apple'),('blue sky','sky cloud'),('green apple','fruit pear');
CREATE TABLE t(id INTEGER PRIMARY KEY,k);
INSERT INTO t VALUES (1,1),(2,3),(3,9);
"""
CASES = [
    ("SELECT id FROM boxes WHERE x0>=1 AND x1<7 ORDER BY id", "2\n3\n"),
    ("SELECT id FROM boxes WHERE id IN (1,3,NULL) ORDER BY id", "1\n3\n"),
    ("SELECT id FROM boxes WHERE id IS 2", "2\n"),
    ("SELECT id FROM boxes WHERE id IS NULL", ""),
    ("SELECT id FROM boxes WHERE id IS NOT NULL ORDER BY id", "1\n2\n3\n"),
    ("SELECT id FROM boxes WHERE id!=2 ORDER BY id", "1\n3\n"),
    ("SELECT id FROM boxes WHERE id IS NOT 1 ORDER BY id", "2\n3\n"),
    ("SELECT id FROM boxes WHERE label LIKE 'r%' ORDER BY id", "1\n"),
    ("SELECT id FROM boxes WHERE label GLOB 'b*' ORDER BY id", "2\n"),
    ("SELECT id FROM boxes WHERE (x0,y0)>(1,1) ORDER BY id", "2\n3\n"),
    ("SELECT id FROM boxes WHERE (x0,y0)<(1,1) ORDER BY id", "1\n"),
    ("SELECT id FROM boxes WHERE (id,x0) IN (VALUES(1,0),(2,1)) ORDER BY id", "1\n2\n"),
    ("SELECT id FROM boxes WHERE id=1 OR x0>4 ORDER BY id", "1\n3\n"),
    ("SELECT t.id,boxes.id FROM t JOIN boxes ON boxes.id=t.k ORDER BY t.id", "1|1\n2|3\n"),
    ("SELECT t.id,boxes.id FROM t LEFT JOIN boxes ON boxes.id=t.k AND boxes.x0>0 ORDER BY t.id", "1|NULL\n2|3\n3|NULL\n"),
    ("SELECT boxes.id,t.id FROM t RIGHT JOIN boxes ON boxes.id=t.k ORDER BY boxes.id", "1|1\n2|NULL\n3|2\n"),
    ("SELECT DISTINCT x0 FROM boxes ORDER BY x0", "0.0\n1.0\n5.0\n"),
    ("SELECT x0,count(*) FROM boxes GROUP BY x0 ORDER BY x0 DESC", "5.0|1\n1.0|1\n0.0|1\n"),
    ("SELECT id FROM boxes ORDER BY 1 DESC NULLS LAST LIMIT 2", "3\n2\n"),
    ("SELECT id FROM boxes ORDER BY id COLLATE BINARY", "1\n2\n3\n"),
    ("SELECT label FROM boxes ORDER BY label COLLATE NOCASE", "blue\ngreen\nred\n"),
    ("SELECT rowid FROM docs WHERE docs MATCH 'apple' ORDER BY rowid", "1\n3\n"),
    ("SELECT rowid FROM docs WHERE title MATCH 'apple' ORDER BY rowid DESC", "3\n1\n"),
    ("SELECT rowid FROM docs WHERE match('apple',title) ORDER BY rowid", "1\n3\n"),
    ("SELECT rowid FROM docs WHERE rowid IN (1,2) ORDER BY rowid", "1\n2\n"),
    ("SELECT rowid FROM docs WHERE rowid>1 AND rowid<=3 ORDER BY rowid", "2\n3\n"),
    ("SELECT value FROM generate_series(1,9,2) ORDER BY value DESC LIMIT 2 OFFSET 1", "7\n5\n"),
    ("SELECT value FROM generate_series(1,9) WHERE value>=3 AND value<6 ORDER BY value", "3\n4\n5\n"),
    ("SELECT value FROM generate_series(1,9) WHERE value IN (2,4,6) ORDER BY value", "2\n4\n6\n"),
    ("SELECT value FROM generate_series(1,9) WHERE value BETWEEN 3 AND 5 ORDER BY value DESC", "5\n4\n3\n"),
    ("SELECT value FROM generate_series WHERE start=2 AND stop=5 AND step=2 ORDER BY value", "2\n4\n"),
    ("SELECT t.id,s.value FROM t JOIN generate_series(1,t.k) s WHERE s.value<=2 ORDER BY t.id,s.value", "1|1\n2|1\n2|2\n3|1\n3|2\n"),
    ("SELECT value FROM generate_series(1,9) ORDER BY value+1 LIMIT 2", "1\n2\n"),
    ("SELECT DISTINCT value FROM generate_series(1,3) ORDER BY value", "1\n2\n3\n"),
    ("SELECT value,count(*) FROM generate_series(1,3) GROUP BY value", "1|1\n2|1\n3|1\n"),
    ("SELECT key,value FROM json_each('[1,null,3]') ORDER BY key", "0|1\n1|NULL\n2|3\n"),
    ("SELECT key,value FROM json_each('{\"a\":2,\"b\":4}') WHERE value>2", "b|4\n"),
    ("SELECT value FROM json_each('[1,2,3]') WHERE key IN (0,2) ORDER BY key", "1\n3\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT 1 FROM json_each('[1,3]') j WHERE j.value=t.k) ORDER BY id", "1\n2\n"),
    ("SELECT key FROM json_tree('{\"a\":[1,2]}') WHERE type='integer' ORDER BY id", "0\n1\n"),
    ("SELECT name FROM pragma_table_info('t') ORDER BY cid", "id\nk\n"),
    ("SELECT name FROM pragma_table_info WHERE arg='t' AND schema='main' ORDER BY cid", "id\nk\n"),
    ("SELECT t.name,p.name FROM sqlite_schema t,pragma_table_info(t.name) p WHERE t.name='t' ORDER BY p.cid", "t|id\nt|k\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("eqp", [False, True])
def test_virtual_table_constraints(run_cli, query, expected, eqp):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP + ("\n.eqp on\n" if eqp else "") + query + ";\n")
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    lines = r.stdout.splitlines(keepends=True)
    if eqp:
        assert lines[0] == "QUERY PLAN\n"
        assert "VIRTUAL TABLE INDEX" in r.stdout
        lines = [line for line in lines if line != "QUERY PLAN\n" and not line.startswith(("|", "`", " "))]
    assert "".join(lines) == expected


@pytest.mark.parametrize("sql,message", [
    ("SELECT * FROM generate_series", "first argument to \"generate_series()\" missing or unusable"),
    ("SELECT * FROM pragma_table_info('t','main',1)", "too many arguments on pragma_table_info() - max 2"),
    ("SELECT * FROM docs WHERE 'apple' MATCH title", "unable to use function MATCH in the requested context"),
])
def test_virtual_table_errors(run_cli, sql, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP + sql + ";")
    assert r.exit_code == 1
    assert message in r.stderr
