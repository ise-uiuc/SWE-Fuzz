import pytest

from test_r3_memory import heap_extension


def composite_setup(n):
    columns = ",".join(f"c{i} INTEGER" for i in range(n))
    names = ",".join(f"c{i}" for i in range(n))
    values = ",".join("1" for _ in range(n))
    return f"CREATE TABLE t({columns}); INSERT INTO t VALUES({values}); CREATE INDEX ti ON t({names}); CREATE TABLE result(x);"


@pytest.mark.parametrize("n", [8,12,16,24])
@pytest.mark.parametrize("kind", ["repeated_in", "equality", "range", "or"])
def test_many_composite_index_search_alternatives(run_cli, n, kind):
    conditions = {
        "repeated_in": " AND ".join(f"c{i} IN (1,2) AND c{i} IN (1,2,3)" for i in range(n)),
        "equality": " AND ".join(f"c{i}=1" for i in range(n)),
        "range": " AND ".join(f"c{i}>=1 AND c{i}<=2" for i in range(n)),
        "or": " OR ".join(f"(c0=1 AND c{i}=1)" for i in range(1,n)),
    }
    sql = composite_setup(n)+f"SELECT count(*) FROM t INDEXED BY ti WHERE {conditions[kind]};"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1\n")


@pytest.mark.parametrize("budget", list(range(8192,65537,512)))
@pytest.mark.parametrize("kind", ["repeated_in", "equality", "range", "or"])
def test_deep_index_plans_under_heap_budget(run_cli, heap_extension, budget, kind):
    n = 16
    conditions = {
        "repeated_in": " AND ".join(f"c{i} IN (1,2) AND c{i} IN (1,2,3)" for i in range(n)),
        "equality": " AND ".join(f"c{i}=1" for i in range(n)),
        "range": " AND ".join(f"c{i}>=1 AND c{i}<=2" for i in range(n)),
        "or": " OR ".join(f"(c0=1 AND c{i}=1)" for i in range(1,n)),
    }
    sql = f".load {heap_extension}\n"+composite_setup(n)+f"SELECT heap_budget({budget}); INSERT INTO result SELECT count(*) FROM t INDEXED BY ti WHERE {conditions[kind]}; SELECT hex(zeroblob(2000000));"
    r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=sql)
    assert r.exit_code == 1
    assert r.stdout == f"{budget}\n"
    assert "out of memory" in r.stderr


@pytest.mark.parametrize("n", [255,256,257])
def test_vector_in_child_term_limit(run_cli, n):
    names = ",".join(f"c{i}" for i in range(n))
    values = ",".join(str(i) for i in range(n))
    sql = f"CREATE TABLE t({names}); CREATE TABLE rhs({names}); INSERT INTO t VALUES({values}); INSERT INTO rhs VALUES({values}); SELECT count(*) FROM t WHERE ({names}) IN (SELECT {names} FROM rhs);"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1\n")


@pytest.mark.parametrize("on,expected", [
    ("1", "1|1\n1|2\n2|1\n2|2\n3|1\n3|2\n"),
    ("r.k=l.id", "1|1\n2|2\n3|NULL\n"),
    ("r.k=l.id AND r.v>0", "1|1\n2|2\n3|NULL\n"),
])
@pytest.mark.parametrize("reverse", [False,True])
def test_distinct_skip_ahead_inside_left_join(run_cli, on, expected, reverse):
    sql = f"""
CREATE TABLE l(id INTEGER PRIMARY KEY); INSERT INTO l VALUES(1),(2),(3);
CREATE TABLE r(k INTEGER,v INTEGER);
WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<100)
INSERT INTO r SELECT 1+(x%2),x FROM q;
CREATE INDEX rk ON r(k,v);
ANALYZE;
PRAGMA reverse_unordered_selects={int(reverse)};
SELECT DISTINCT l.id,r.k FROM l LEFT JOIN r INDEXED BY rk ON {on} ORDER BY l.id,r.k;
"""
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_expression_indexes_for_noncovering_or_scan(run_cli):
    sql = """
CREATE TABLE t(a TEXT,b TEXT,payload TEXT);
INSERT INTO t VALUES('x','q','one'),('r','y','two'),('z','z','three');
CREATE INDEX ta ON t(lower(a)); CREATE INDEX tb ON t(lower(b));
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000 1'; ANALYZE sqlite_schema;
.eqp on
SELECT payload FROM t WHERE lower(a)='x' OR lower(b)='y' ORDER BY payload;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert r.exit_code == 0
    assert r.stderr == ""
    assert "MULTI-INDEX OR" in r.stdout
    assert "USING INDEX ta" in r.stdout
    assert "USING INDEX tb" in r.stdout
    assert r.stdout.endswith("one\ntwo\n")
