import pytest


SETUP = """
CREATE TABLE s(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,c INTEGER,d INTEGER,payload TEXT);
WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<5000)
INSERT INTO s SELECT x,x%4,x,x%10,CASE WHEN x%7=0 THEN NULL ELSE x%7 END,'v'||x FROM q;
CREATE INDEX sab ON s(a,b);
CREATE INDEX sad ON s(a DESC,b DESC);
CREATE INDEX scab ON s(c,a,b);
CREATE INDEX sd ON s(d);
ANALYZE;
"""
CASES = [
    ("sab", "b>=4997", "b", [4997,4998,4999,5000], "ANY(a)"),
    ("sad", "b>=4997", "a DESC,b DESC", [4999,4998,4997,5000], "ANY(a)"),
    ("sab", "b=4999", "b", [4999], "ANY(a)"),
    ("sab", "b IN (4997,4999)", "b DESC", [4999,4997], "ANY(a)"),
    ("scab", "b>=4998", "c,a,b", [5000,4998,4999], "ANY(c)"),
    ("sab", "a IN (0,1) AND b>4990 AND b<4998", "a,b", [4992,4996,4993,4997], "a=?"),
    ("sad", "a IN (0,1) AND b BETWEEN 4990 AND 4997", "a DESC,b DESC", [4997,4993,4996,4992], "a=?"),
    ("sab", "a=2 AND b IN (4990,4994,4998)", "b DESC", [4998,4994,4990], "a=?"),
    ("sab", "(a,b) IN (VALUES(2,4998),(1,4997))", "a,b", [4997,4998], "INDEX sab"),
    ("sab", "(a,b)>=(3,4990) AND (a,b)<(3,5000)", "b", [4991,4995,4999], "(a,b)>"),
    ("sad", "(a,b)>(3,4990) AND (a,b)<=(3,5000)", "b DESC", [4999,4995,4991], "(a,b)>"),
    ("sd", "d IS NULL AND id>4990", "id", [4991,4998], "d=?"),
    ("sd", "d IS NOT NULL AND id>4996", "d NULLS LAST,id", [4999,5000,4997], "d>?"),
    ("sab", "a IS 1 AND b>4995", "id", [4997], "a=?"),
    ("sab", "a=1 AND a=2", "id", [], "INDEX sab"),
]


@pytest.mark.parametrize("index,where,order,ids,plan", CASES)
@pytest.mark.parametrize("reverse", [False, True])
def test_analyzed_index_ranges(run_cli, index, where, order, ids, plan, reverse):
    query = f"SELECT id,payload FROM s INDEXED BY {index} WHERE {where} ORDER BY {order};"
    r = run_cli("-batch", ":memory:", stdin=SETUP + f"PRAGMA reverse_unordered_selects={int(reverse)};\n.eqp on\n" + query)
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert plan in r.stdout
    result = "".join(line for line in r.stdout.splitlines(keepends=True)
                     if line != "QUERY PLAN\n" and not line.startswith(("|", "`", " ")))
    assert result == "".join(f"{i}|v{i}\n" for i in ids)


@pytest.mark.parametrize("index", [False, True])
@pytest.mark.parametrize("automatic", [False, True])
def test_bloom_filter_and_automatic_indexes(run_cli, index, automatic):
    sql = f"""
PRAGMA automatic_index={int(automatic)};
CREATE TABLE l(id INTEGER PRIMARY KEY,a,b);
CREATE TABLE r(id INTEGER PRIMARY KEY,a,b);
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<999) INSERT INTO l SELECT x,x%100,x%7 FROM q;
WITH RECURSIVE q(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM q WHERE x<19) INSERT INTO r SELECT x,x,x%7 FROM q;
{'CREATE INDEX ra ON r(a);' if index else ''}
ANALYZE;
.eqp on
SELECT count(*) FROM l CROSS JOIN r WHERE l.a=r.a AND r.a<3;
SELECT count(*) FROM l CROSS JOIN r WHERE l.a=r.a AND l.b=r.b;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    result = "".join(line for line in r.stdout.splitlines(keepends=True)
                     if line != "QUERY PLAN\n" and not line.startswith(("|", "`", " ")))
    assert result == "30\n40\n"
    if index:
        assert "BLOOM FILTER ON r (a=?)" in r.stdout
        assert "USING INDEX ra (a=?)" in r.stdout
    elif automatic:
        assert "USING AUTOMATIC PARTIAL COVERING INDEX (a=?)" in r.stdout
        assert "USING AUTOMATIC COVERING INDEX (b=? AND a=?)" in r.stdout
    else:
        assert "`--SCAN r" in r.stdout


@pytest.mark.parametrize("strict", [False, True])
def test_partial_index_constant_columns(run_cli, strict):
    sql = f"""
CREATE TABLE p(id INTEGER PRIMARY KEY,a TEXT,b INTEGER,c INTEGER) {'STRICT' if strict else ''};
INSERT INTO p VALUES (1,'active',1,9),(2,'active',2,8),(3,'inactive',3,7);
CREATE INDEX pi ON p(b,c) WHERE a='active' AND c IS NOT NULL;
CREATE INDEX pe ON p(b) WHERE b=2;
.eqp on
SELECT id,a,b,c FROM p INDEXED BY pi WHERE a='active' AND c IS NOT NULL AND b>=1 ORDER BY b;
SELECT id,b FROM p INDEXED BY pe WHERE b=2;
SELECT q.id,p.a FROM (SELECT 1 id UNION ALL SELECT 3) q LEFT JOIN p INDEXED BY pi ON q.id=p.id AND p.a='active' AND p.c IS NOT NULL ORDER BY q.id;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert "USING COVERING INDEX pi" in r.stdout
    result = "".join(line for line in r.stdout.splitlines(keepends=True)
                     if line != "QUERY PLAN\n" and not line.startswith(("|", "`", " ")))
    assert result == "1|active|1|9\n2|active|2|8\n2|2\n1|active\n3|NULL\n"


def test_wide_automatic_covering_index(run_cli):
    columns = ",".join(f"c{i} INTEGER" for i in range(70))
    first = ",".join(str(i) for i in range(70))
    second = ",".join(str(i+100) for i in range(70))
    sql = f"""
CREATE TABLE wide({columns});
INSERT INTO wide VALUES ({first}),({second});
CREATE TABLE keys(k);
INSERT INTO keys VALUES(0),(100),(999);
.eqp on
SELECT k,c69 FROM keys CROSS JOIN wide ON c0=k ORDER BY k;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 0, r.stderr
    assert "USING AUTOMATIC COVERING INDEX (c0=?)" in r.stdout
    assert r.stdout.endswith("0|69\n100|169\n")


@pytest.mark.parametrize("style", ["star", "reversed", "left", "cross", "self"])
@pytest.mark.parametrize("analyze", [False, True])
def test_join_order_for_star_and_self_joins(run_cli, style, analyze):
    setup = "CREATE TABLE fact(id INTEGER PRIMARY KEY,a,b,c,d);\n"
    setup += "INSERT INTO fact VALUES " + ",".join(
        f"({i},{i%7},{i%5},{i%3},{i%2})" for i in range(1,1001)) + ";\n"
    for dim in "abcd":
        setup += f"CREATE TABLE {dim}(id INTEGER PRIMARY KEY,label);\n"
        setup += f"INSERT INTO {dim} VALUES " + ",".join(f"({i},'x{i}')" for i in range(10)) + ";\n"
        setup += f"CREATE INDEX f{dim} ON fact({dim});\n"
    joins = "fact f JOIN a ON a.id=f.a JOIN b ON b.id=f.b JOIN c ON c.id=f.c JOIN d ON d.id=f.d"
    if style == "reversed":
        joins = "a,b,c,d,fact f"
    if style == "left":
        joins = joins.replace(" JOIN ", " LEFT JOIN ")
    if style == "cross":
        joins = joins.replace(" JOIN ", " CROSS JOIN ")
    if style == "self":
        joins += " JOIN fact g ON g.id=f.id"
    query = f"SELECT count(*),sum(f.id) FROM {joins} WHERE a.id=f.a AND b.id=f.b AND c.id=f.c AND d.id=f.d AND a.id<3;"
    r = run_cli("-batch", ":memory:", stdin=setup + ("ANALYZE;\n" if analyze else "") + ".eqp on\n" + query)
    wanted = [i for i in range(1,1001) if i%7<3]
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert r.stdout.endswith(f"{len(wanted)}|{sum(wanted)}\n")
    assert "SEARCH" in r.stdout
