import pytest


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("transitive", [False, True])
def test_multiple_index_bloom_filters_with_common_outer_key(run_cli, enabled, transitive):
    prefix = "" if enabled else ".testctrl optimizations -BloomFilter\n"
    sql = prefix+"""
CREATE TABLE l(k); INSERT INTO l VALUES(1),(2),(3),(999);
CREATE TABLE u(k INTEGER,v INTEGER); INSERT INTO u VALUES(1,10),(2,0),(3,30);
CREATE TABLE r(k INTEGER,v INTEGER); INSERT INTO r VALUES(1,100),(2,200),(3,300);
CREATE INDEX uk ON u(k); CREATE INDEX rk ON r(k);
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100 1' WHERE tbl IN ('u','r');
ANALYZE sqlite_schema;
.eqp on
SELECT l.k,u.v,r.v FROM l CROSS JOIN u INDEXED BY uk CROSS JOIN r INDEXED BY rk
WHERE u.k=l.k AND r.k=l.k AND u.v>0 AND r.v>0 ORDER BY l.k;
"""
    if enabled:
        plan = (
            "QUERY PLAN\n|--SCAN l\n|--BLOOM FILTER ON u (k=?)\n"
            "|--SEARCH u USING INDEX uk (k=?)\n|--BLOOM FILTER ON r (k=?)\n"
            "|--SEARCH r USING INDEX rk (k=?)\n`--USE TEMP B-TREE FOR ORDER BY\n"
        )
    else:
        plan = (
            "+All -BloomFilter\nQUERY PLAN\n|--SCAN l\n"
            "|--SEARCH u USING INDEX uk (k=?)\n|--SEARCH r USING INDEX rk (k=?)\n"
            "`--USE TEMP B-TREE FOR ORDER BY\n"
        )
    if not transitive:
        # Make both search keys refer directly to l, allowing the second
        # filter to run before entering the intervening table loop.
        sql = ".testctrl optimizations -Transitive\n"+sql
        plan = "+All -Transitive\n"+plan.replace("+All -BloomFilter\n", "+All -Transitive -BloomFilter\n")
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", plan+"1|10|100\n3|30|300\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT DISTINCT a+0,a,b FROM t ORDER BY a", "1|1|10\n2|2|20\n"),
    ("SELECT u.a,(SELECT DISTINCT u.a FROM t) FROM u ORDER BY u.a", "1|1\n2|2\n"),
    ("SELECT u.a,(SELECT count(DISTINCT u.a) FROM t) FROM u ORDER BY u.a", "1|2\n"),
])
def test_distinct_unique_index_column_matching_with_outer_columns(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER NOT NULL,b INTEGER NOT NULL);
CREATE UNIQUE INDEX ti ON t(a,b); INSERT INTO t VALUES(1,10),(2,20);
CREATE TABLE u(a INTEGER); INSERT INTO u VALUES(1),(2);
"""+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)
