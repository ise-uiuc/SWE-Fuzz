import pytest


@pytest.mark.parametrize("query,expected", [
    ("SELECT t.*,u.* FROM t LEFT JOIN u USING(a)", "1|10|NULL|NULL\n2|20|2|200\n3|30|NULL|NULL\n"),
    ("SELECT t.*,u.b FROM main.t JOIN u USING(a)", "2|20|200\n"),
    ("SELECT row_number() OVER w,b FROM t WINDOW base AS (PARTITION BY a),w AS (base ORDER BY b)", "1|10\n1|20\n1|30\n"),
    ("SELECT row_number() OVER w,b FROM t WINDOW base AS (ORDER BY a),w AS (base ROWS UNBOUNDED PRECEDING)", "1|10\n2|20\n3|30\n"),
])
def test_rename_table_and_columns_used_by_qualified_star_or_named_window(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER); INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE TABLE u(a INTEGER,b INTEGER); INSERT INTO u VALUES(2,200);
CREATE VIEW v AS {query};
ALTER TABLE t RENAME COLUMN b TO amount;
ALTER TABLE t RENAME TO renamed;
SELECT * FROM v;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


def test_rename_column_in_nonconstant_window_offset(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10);
CREATE VIEW v AS SELECT sum(b) OVER (ORDER BY a ROWS a PRECEDING) total FROM t;
ALTER TABLE t RENAME COLUMN b TO amount;
SELECT name FROM pragma_table_info('t') ORDER BY cid;
SELECT * FROM v;
""")
    assert result.exit_code == 1
    assert result.stdout == "a\namount\n"
    assert "frame starting offset must be a non-negative integer" in result.stderr


@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM (SELECT a FROM t) ORDER BY a LIMIT 2", "1\n2\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t ORDER BY a) SELECT a FROM q", "1\n2\n3\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t ORDER BY a) SELECT a FROM q ORDER BY a DESC", "3\n2\n1\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t ORDER BY a LIMIT 2) SELECT a FROM q", "1\n2\n"),
])
def test_reverse_scan_order_retains_materialized_cte_order(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin="PRAGMA reverse_unordered_selects=ON; CREATE TABLE t(a); INSERT INTO t VALUES(2),(3),(1);"+query+";")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


def test_dbpage_update_checks_attached_schemas(run_cli, tmp_path):
    database = tmp_path / "pages.db"
    other = tmp_path / "attached.db"
    result = run_cli("-batch", str(database), stdin=f"""
PRAGMA page_size=4096;
CREATE TABLE t(a); INSERT INTO t VALUES(7);
ATTACH '{other}' AS aux;
CREATE TABLE aux.u(b); INSERT INTO aux.u VALUES(9);
UPDATE sqlite_dbpage SET data=data WHERE schema='main' AND pgno=2;
UPDATE sqlite_dbpage SET data=data WHERE schema='aux' AND pgno=2;
SELECT a FROM t; SELECT b FROM aux.u;
PRAGMA main.integrity_check; PRAGMA aux.integrity_check;
""")
    assert result.exit_code == 1
    assert result.stdout == "7\n9\nok\nok\n"
    assert result.stderr.count("read-only") == 2


@pytest.mark.parametrize("query,message", [
    ("SELECT sum(b) OVER w2 FROM t WINDOW w AS (PARTITION BY a),w2 AS (w PARTITION BY b)", "cannot override PARTITION clause of window: w"),
])
def test_named_window_chain_rejections(run_cli, query, message):
    result = run_cli("-batch", ":memory:", stdin="CREATE TABLE t(a,b);"+query+";")
    assert result.exit_code == 1
    assert message in result.stderr


def test_missing_base_window_keeps_explicit_order(run_cli):
    # A missing base in a WINDOW definition contributes no clauses;
    # the explicit ORDER BY still defines cumulative sums.
    result = run_cli("-batch", ":memory:", stdin="CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20); SELECT sum(b) OVER w FROM t WINDOW w AS (missing ORDER BY a);")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","10\n30\n")
