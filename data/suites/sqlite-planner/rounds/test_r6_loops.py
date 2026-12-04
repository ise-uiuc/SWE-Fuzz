import pytest


JOIN_SETUP = """
CREATE TABLE l(a); INSERT INTO l VALUES(1),(2);
CREATE TABLE m(a,k,v); INSERT INTO m VALUES(1,10,100),(1,99,990),(2,20,200),(2,30,300);
CREATE TABLE h(tag); INSERT INTO h VALUES('x'),('y');
CREATE TABLE r(k INTEGER,v); INSERT INTO r VALUES(10,100),(30,300);
CREATE INDEX rk ON r(k); CREATE INDEX rkv ON r(k,v);
CREATE TABLE r2(k INTEGER); INSERT INTO r2 VALUES(10),(30); CREATE INDEX r2k ON r2(k);
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100000' WHERE tbl='m';
UPDATE sqlite_stat1 SET stat='10000 1' WHERE tbl='r';
UPDATE sqlite_stat1 SET stat='10000 1000 1' WHERE idx='rkv';
ANALYZE sqlite_schema;
"""


@pytest.mark.parametrize("control", ["-Transitive", "-Transitive -JoinMiss", "-Transitive -BloomFilter"])
@pytest.mark.parametrize("extra", ["", " CROSS JOIN r2 INDEXED BY r2k ON r2.k=m.k+0"])
@pytest.mark.parametrize("lookup", [
    "r INDEXED BY rk ON r.k=m.k",
    "r INDEXED BY rkv ON r.k=m.k AND r.v=m.v",
    "r INDEXED BY rkv ON r.k=m.k AND r.v=m.v+l.a-l.a",
    "r INDEXED BY rk ON r.k=m.k+abs(random()%1)",
    "r INDEXED BY rkv ON r.v=m.v",
])
def test_join_miss_after_automatic_index_and_intervening_loop(run_cli, control, extra, lookup):
    result = run_cli("-batch", ":memory:", stdin=f".testctrl optimizations {control}\n"+JOIN_SETUP+f"""
SELECT l.a,h.tag,m.k,r.v FROM l CROSS JOIN m ON m.a=l.a
CROSS JOIN h CROSS JOIN {lookup}{extra}
ORDER BY l.a,h.tag,m.k;
""")
    banner = {
        "-Transitive": "+All -Transitive\n",
        "-Transitive -JoinMiss": "+All -JoinMiss -Transitive\n",
        "-Transitive -BloomFilter": "+All -Transitive -BloomFilter\n",
    }[control]
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", banner+"1|x|10|100\n1|y|10|100\n2|x|30|300\n2|y|30|300\n"
    )


@pytest.mark.parametrize("extra_predicate", ["", " AND r.v>0"])
def test_index_bloom_filter_pulled_through_a_rowid_bloom_filter(run_cli, extra_predicate):
    # The first filter uses an integer primary key; the later filter uses
    # an ordinary index. Both keys depend only on the outer l row.
    result = run_cli("-batch", ":memory:", stdin=f"""
.testctrl optimizations -Transitive
CREATE TABLE l(k); INSERT INTO l VALUES(1),(2),(3),(999);
CREATE TABLE u(k INTEGER PRIMARY KEY,v); INSERT INTO u VALUES(1,10),(2,0),(3,30);
CREATE TABLE r(k INTEGER,v); INSERT INTO r VALUES(1,100),(2,200),(3,300);
CREATE INDEX rk ON r(k); ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100' WHERE tbl='u';
UPDATE sqlite_stat1 SET stat='100 1' WHERE tbl='r'; ANALYZE sqlite_schema;
SELECT l.k,u.v,r.v FROM l CROSS JOIN u JOIN r INDEXED BY rk
WHERE u.k=l.k AND r.k=l.k AND u.v>0{extra_predicate} ORDER BY l.k;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "+All -Transitive\n1|10|100\n3|30|300\n"
    )


@pytest.mark.parametrize("ordering", ["r.v ASC NULLS LAST", "r.v DESC NULLS FIRST"])
def test_join_miss_with_big_null_sort_and_limit(run_cli, ordering):
    result = run_cli("-batch", ":memory:", stdin=JOIN_SETUP+f"""
SELECT l.a,m.k,r.v FROM l CROSS JOIN m ON m.a=l.a
CROSS JOIN r INDEXED BY rkv ON r.k=m.k ORDER BY {ordering} LIMIT 1;
""")
    expected = "1|10|100\n" if ordering.startswith("r.v ASC") else "2|30|300\n"
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)
