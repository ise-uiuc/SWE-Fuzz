from pathlib import Path
import subprocess
import pytest
from test_r2_vtab import SOURCE as VIRTUAL_TABLE_SOURCE


# ---- targeted: select__sqlite3Select_and11 ----
# SELECT planner regressions exercised through the sqlite3 shell.
SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER);
INSERT INTO t VALUES(1,10),(1,20),(2,30),(3,30);
CREATE TABLE u(a INTEGER,b INTEGER);
INSERT INTO u VALUES(2,200),(4,400);
"""


@pytest.mark.parametrize("query,expected", [
    # A window keeps DISTINCT/ORDER BY from being rewritten as GROUP BY.
    ("SELECT DISTINCT row_number() OVER () AS n FROM t ORDER BY n",
     "1\n2\n3\n4\n"),
    ("SELECT DISTINCT row_number() OVER () FROM t "
     "ORDER BY row_number() OVER ()", "1\n2\n3\n4\n"),
    ("SELECT DISTINCT row_number() OVER (),row_number() OVER () "
     "FROM t ORDER BY 1,2", "1|1\n2|2\n3|3\n4|4\n"),
    # A single distinct aggregate with and without a GROUP BY.
    ("SELECT count(DISTINCT b) FROM t", "3\n"),
    ("SELECT a,count(DISTINCT b) FROM t GROUP BY a ORDER BY a",
     "1|2\n2|1\n3|1\n"),
    ("SELECT count(*) FROM t", "4\n"),
    ("SELECT count(*) FILTER (WHERE a>1) FROM t", "2\n"),
    # Star expansion must find USING columns in later join terms.
    ("SELECT * FROM (t FULL JOIN u USING(a)) ORDER BY a,b",
     "1|10|NULL\n1|20|NULL\n2|30|200\n3|30|NULL\n4|NULL|400\n"),
    # Flattening the LEFT JOIN wraps this computed value in IF_NULL_ROW.
    ("SELECT DISTINCT q.a+1 FROM t LEFT JOIN (SELECT a FROM u) q "
     "ON q.a=t.a ORDER BY 1", "NULL\n3\n"),
])
def test_select_results(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:",
                     stdin=SETUP + query + ";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_aggregate_reads_an_indexed_expression(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP + """
CREATE INDEX tx ON t(abs(b));
SELECT a,sum(abs(b)) FROM t INDEXED BY tx GROUP BY a ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|30\n2|30\n3|30\n",
    )


def test_correlated_having_retains_outer_aggregate_reference(run_cli):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="""
CREATE TABLE t(a); INSERT INTO t VALUES(0),(1),(1),(2);
CREATE TABLE u(a,b); INSERT INTO u VALUES(1,10),(1,20),(2,7);
SELECT t.a,(SELECT sum(u.b) FROM u GROUP BY t.a HAVING t.a)
FROM t GROUP BY t.a ORDER BY t.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "0|NULL\n1|37\n2|37\n",
    )


def test_view_of_innocuous_virtual_table(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
PRAGMA trusted_schema=OFF;
CREATE VIEW series AS SELECT value FROM generate_series(2,4);
SELECT value FROM series ORDER BY value;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n3\n4\n")


def test_duplicate_cte_in_dml_is_rejected(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a);
WITH q AS (VALUES(1)),q AS (VALUES(2)) INSERT INTO t SELECT * FROM q;
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "duplicate WITH table name: q" in result.stderr


def test_correlated_aggregate_over_right_join(run_cli):
    # The aggregate belongs to the outer SELECT. The inner one consequently
    # has no aggregate functions of its own when its RIGHT JOIN is planned.
    result = run_cli("-batch", ":memory:", stdin=SETUP + """
SELECT (SELECT sum(t.b) FROM u RIGHT JOIN u AS v ON u.a=v.a) FROM t;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "90\n")


@pytest.mark.parametrize("grouping", ["", " GROUP BY a"])
def test_distinct_aggregate_without_arguments_is_rejected(run_cli, grouping):
    result = run_cli("-batch", ":memory:",
                     stdin=SETUP + f"SELECT count(DISTINCT) FROM t{grouping};")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "DISTINCT aggregates must have exactly one argument" in result.stderr


@pytest.fixture(scope="module")
def ddl_prepare_extension(tmp_path_factory):
    """Expose the public prepare_v3 FROM_DDL option to the shell."""
    directory = tmp_path_factory.mktemp("ddl_prepare")
    source = directory / "ddlprepare.c"
    source.write_text(r'''
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
static void ddl_query(sqlite3_context *ctx,int argc,sqlite3_value **argv){
  sqlite3 *db = sqlite3_context_db_handle(ctx);
  sqlite3_stmt *stmt = 0;
  int rc = sqlite3_prepare_v3(db,(const char*)sqlite3_value_text(argv[0]),
                            -1,SQLITE_PREPARE_FROM_DDL,&stmt,0);
  if(rc==SQLITE_OK){
    rc = sqlite3_step(stmt);
    if(rc==SQLITE_ROW){
      sqlite3_result_value(ctx,sqlite3_column_value(stmt,0));
    }else if(rc==SQLITE_DONE){
      sqlite3_result_null(ctx);
    }else{
      sqlite3_result_error(ctx,sqlite3_errmsg(db),-1);
    }
  }else{
    sqlite3_result_error(ctx,sqlite3_errmsg(db),-1);
  }
  sqlite3_finalize(stmt);
}
int sqlite3_ddlprepare_init(sqlite3 *db,char **err,const sqlite3_api_routines *api){
  SQLITE_EXTENSION_INIT2(api);
  return sqlite3_create_function(db,"ddl_query",1,SQLITE_UTF8,0,ddl_query,0,0);
}
''')
    library = directory / "ddlprepare.so"
    repo = Path(__file__).resolve().parents[4]
    built = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo / "src"), str(source),
         "-o", str(library)], capture_output=True, text=True, timeout=30,
    )
    assert built.returncode == 0, built.stderr
    return library


def test_prepare_from_ddl_allows_innocuous_virtual_table(run_cli, ddl_prepare_extension):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {ddl_prepare_extension}
PRAGMA trusted_schema=OFF;
SELECT ddl_query('SELECT sum(value) FROM generate_series(2,4)');
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "9\n")


@pytest.fixture(scope="module")
def hidden_only_extension(tmp_path_factory):
    directory = tmp_path_factory.mktemp("hidden_only")
    source = directory / "branchprobe.c"
    # The existing builder supplies a complete table module. Here every
    # column is hidden, so SELECT * expands to an empty result list.
    source.write_text(VIRTUAL_TABLE_SOURCE.replace(
        "CREATE TABLE x(a INT,b INT,c TEXT COLLATE NOCASE)",
        "CREATE TABLE x(a INT HIDDEN,b INT HIDDEN,c TEXT HIDDEN)",
    ))
    library = directory / "branchprobe.so"
    repo = Path(__file__).resolve().parents[4]
    built = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo / "src"),
         str(source), "-o", str(library)],
        capture_output=True, text=True, timeout=30,
    )
    assert built.returncode == 0, built.stderr
    return library


def test_cte_star_over_hidden_only_table_is_rejected(run_cli, hidden_only_extension):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {hidden_only_extension}
CREATE VIRTUAL TABLE hidden_table USING branchprobe;
WITH q(x) AS (SELECT * FROM hidden_table) SELECT x FROM q;
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "no tables specified" in result.stderr


def test_repeated_materialized_view_reuses_rows(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP + """
CREATE VIEW v AS SELECT a,sum(b) AS s FROM t GROUP BY a;
SELECT x.a,x.s,y.s,z.s FROM v AS x JOIN v AS y USING(a)
JOIN v AS z USING(a) ORDER BY x.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|30|30|30\n2|30|30|30\n3|30|30|30\n",
    )


def test_ordered_aggregate_with_separate_payload(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP + """
SELECT group_concat(a ORDER BY b DESC,a DESC) FROM t;
SELECT group_concat(DISTINCT a ORDER BY b DESC) FROM t;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "3,2,1,1\n2,3,1\n",
    )


def test_recursive_cte_names_are_distinct_from_subqueries(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
WITH RECURSIVE q(x) AS (
  VALUES(1) UNION ALL SELECT q.x+step.n FROM q,(SELECT 1 AS n) AS step
  WHERE q.x<3
) SELECT x FROM q ORDER BY x;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "1\n2\n3\n")


def test_right_join_distinct_aggregate_keeps_unmatched_rows(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP + """
SELECT count(DISTINCT u.a) FROM t RIGHT JOIN u ON t.a=u.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n")


def test_exists_join_preserves_matching_outer_rows(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP + """
SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u WHERE u.a=t.a) ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n")


@pytest.fixture(scope="module")
def null_vtab_extension(tmp_path_factory):
    """A faulty module that declares columns but returns no table object."""
    directory = tmp_path_factory.mktemp("null_vtab")
    source = directory / "branchprobe.c"
    source.write_text(VIRTUAL_TABLE_SOURCE.replace(
        "*out=&t->base; return SQLITE_OK;",
        "sqlite3_free(t); *out=0; return SQLITE_OK;",
    ).replace(".xCreate=connect", ".xCreate=0"))
    library = directory / "branchprobe.so"
    repo = Path(__file__).resolve().parents[4]
    built = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo / "src"),
         str(source), "-o", str(library)],
        capture_output=True, text=True, timeout=30,
    )
    assert built.returncode == 0, built.stderr
    return library


def test_cte_arity_error_with_missing_virtual_table_object(
    run_cli, ddl_prepare_extension, null_vtab_extension,
):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {ddl_prepare_extension}
.load {null_vtab_extension}
SELECT ddl_query('WITH q(x,y) AS (SELECT a FROM branchprobe) SELECT * FROM q');
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "table q has 1 values for 2 columns" in result.stderr

# ---- targeted: where__wherePathSatisfiesOrderBy_and11 ----
# Planner edge cases exercised by sending SQL to the sqlite3 shell.
def test_numeric_equality_without_an_explicit_collation(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b INTEGER);
CREATE INDEX ta ON t(a);
INSERT INTO t VALUES(1,11),(1,10),(2,20);
SELECT a,b FROM t WHERE a=1 ORDER BY a,b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|10\n1|11\n",
    )


def test_row_value_range_includes_the_implicit_rowid(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b INTEGER);
CREATE INDEX ta ON t(a);
INSERT INTO t VALUES(1,10),(1,11),(2,20),(3,30);
SELECT a,rowid FROM t WHERE (a,rowid)>(1,1) ORDER BY a,rowid;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|2\n2|3\n3|4\n",
    )


@pytest.mark.parametrize("predicate", ["a=1 COLLATE missing", "(a,b)>(1,1 COLLATE missing)"])
def test_missing_comparison_collation_reports_an_error(run_cli, predicate):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER);
CREATE INDEX tab ON t(a,b);
SELECT a FROM t WHERE {predicate} ORDER BY a,b;
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "no such collation sequence: missing" in result.stderr


@pytest.mark.parametrize("order", ["x.rowid,y.rowid,z.rowid", "x.a,y.a,z.a", "x.a,y.rowid,z.b", "y.a,x.a,z.a"])
def test_join_paths_with_different_ordering_progress(run_cli, order):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER NOT NULL,b INTEGER);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE UNIQUE INDEX ta ON t(a);
CREATE INDEX tb ON t(b);
SELECT x.a,y.a,z.a FROM t x JOIN t y ON x.b=y.b
JOIN t z ON y.a=z.a ORDER BY {order};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|1|1\n2|2|2\n3|3|3\n",
    )


@pytest.mark.parametrize("stat", [
    "1000000 100000 10000 1", "1000000 1 100000 1",
    "1000000 100000 1 100000", "1000000 1000000 1000000 1",
    "1000000 100000 100000 100000", "1000000 1 1 1",
])
def test_dominated_index_candidates_preserve_results(run_cli, stat):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER,c INTEGER,payload TEXT);
INSERT INTO t VALUES(1,10,100,'x'),(2,10,100,'y');
CREATE INDEX abc ON t(a,b,c);
CREATE INDEX acb ON t(a,c,b);
CREATE INDEX bc ON t(b,c);
ANALYZE;
UPDATE sqlite_stat1 SET stat='{stat}' WHERE idx IN ('abc','acb');
UPDATE sqlite_stat1 SET stat='1000000 100000 1' WHERE idx='bc';
ANALYZE sqlite_schema;
SELECT a,payload FROM t WHERE b=10 AND c=100 ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|x\n2|y\n",
    )


@pytest.mark.parametrize("order", ["x.rowid,z.rowid", "x.a,y.a,z.a"])
def test_range_scan_competes_with_a_partially_ordered_join(run_cli, order):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER NOT NULL,b INTEGER);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE UNIQUE INDEX ta ON t(a);
CREATE INDEX tb ON t(b);
SELECT x.a,y.a,z.a FROM t x CROSS JOIN t y CROSS JOIN t z
WHERE x.b>0 AND y.a=x.a AND z.a=y.a ORDER BY {order};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|1|1\n2|2|2\n3|3|3\n",
    )


@pytest.mark.parametrize("outer_order", ["(SELECT o.a)", "abs(o.a)", "o.a+0"])
def test_correlated_sort_expression_merges_final_join_paths(run_cli, outer_order):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER NOT NULL,b INTEGER);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE UNIQUE INDEX ta ON t(a);
CREATE INDEX tb ON t(b);
SELECT o.a,(SELECT x.a FROM t x CROSS JOIN t y
 WHERE x.b>0 AND y.a=x.a ORDER BY x.rowid,{outer_order} LIMIT 1)
FROM t o ORDER BY o.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|1\n2|1\n3|1\n",
    )


@pytest.mark.parametrize("stat", ["1000000 1000000", "1000000 1000000 sz=1000", "100 100"])
def test_unselective_index_replaces_an_automatic_join_candidate(run_cli, stat):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER,payload TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a);
CREATE TABLE u(a INTEGER);
INSERT INTO u VALUES(1),(3);
ANALYZE;
UPDATE sqlite_stat1 SET stat='{stat}' WHERE idx='ta';
ANALYZE sqlite_schema;
SELECT t.a,t.payload FROM u CROSS JOIN t WHERE t.a=u.a;
""")
    assert (result.exit_code, result.stderr) == (0, "")
    assert sorted(result.stdout.splitlines()) == ["1|x", "3|z"]


@pytest.mark.parametrize("stat", ["1000000 1000000 1", "1000000 1000000 1 sz=1000", "100 100 1"])
def test_composite_index_prefix_competes_with_a_join_autoindex(run_cli, stat):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a INTEGER,b INTEGER,payload TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,10,'z');
CREATE INDEX tba ON t(b,a);
CREATE TABLE u(a INTEGER);
INSERT INTO u VALUES(1),(3);
ANALYZE;
UPDATE sqlite_stat1 SET stat='{stat}' WHERE idx='tba';
ANALYZE sqlite_schema;
SELECT t.a,t.payload FROM u CROSS JOIN t WHERE t.a=u.a AND t.b=10;
""")
    assert (result.exit_code, result.stderr) == (0, "")
    assert sorted(result.stdout.splitlines()) == ["1|x", "3|z"]


@pytest.mark.parametrize("stat", ["1000000", "18446744073709551615"])
def test_star_join_with_extreme_user_supplied_statistics(run_cli, stat):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE fact(id INTEGER PRIMARY KEY,x INTEGER,y INTEGER,z INTEGER);
INSERT INTO fact VALUES(7,1,2,3);
CREATE TABLE dx(id INTEGER PRIMARY KEY); INSERT INTO dx VALUES(1);
CREATE TABLE dy(id INTEGER PRIMARY KEY); INSERT INTO dy VALUES(2);
CREATE TABLE dz(id INTEGER PRIMARY KEY); INSERT INTO dz VALUES(3);
ANALYZE;
UPDATE sqlite_stat1 SET stat='{stat}' WHERE tbl='fact';
ANALYZE sqlite_schema;
SELECT fact.id FROM fact JOIN dx ON dx.id=fact.x
JOIN dy ON dy.id=fact.y JOIN dz ON dz.id=fact.z;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "7\n")


def test_empty_and_nonempty_in_lists_use_sql_semantics(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b INTEGER);
CREATE INDEX ta ON t(a,b);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
SELECT a FROM t WHERE a IN () ORDER BY a;
SELECT a FROM t WHERE a NOT IN () ORDER BY a;
SELECT a FROM t WHERE a IN (1,3) ORDER BY a,b;
SELECT min(b) FROM t WHERE a IN (1,3);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1\n2\n3\n1\n3\n10\n",
    )


def test_reverse_scans_preserve_a_materialized_cte_order(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER);
INSERT INTO t VALUES(1),(2),(3);
PRAGMA reverse_unordered_selects=ON;
WITH q AS MATERIALIZED (SELECT a FROM t ORDER BY a) SELECT a FROM q;
WITH q AS MATERIALIZED (SELECT a FROM t) SELECT a FROM q;
SELECT 17;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1\n2\n3\n1\n2\n3\n17\n",
    )


def test_onepass_update_finds_an_index_later_in_the_schema_list(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER UNIQUE,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y');
CREATE INDEX tb ON t(b);
CREATE INDEX tc ON t(c);
UPDATE t SET b=11 WHERE a=1;
SELECT a,b,c FROM t ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|11|x\n2|20|y\n",
    )


def test_infix_pattern_operators_are_costed_as_residual_filters(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,c TEXT);
CREATE INDEX ta ON t(a);
INSERT INTO t VALUES(1,'aX'),(2,'abc'),(3,'b');
SELECT a FROM t WHERE c LIKE 'a%' ORDER BY a;
SELECT a FROM t WHERE c GLOB 'a*' ORDER BY a;
SELECT a FROM t WHERE c REGEXP '^a' ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1\n2\n1\n2\n1\n2\n",
    )


def test_unused_left_join_before_a_right_join_preserves_rows(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE a(id INTEGER PRIMARY KEY); INSERT INTO a VALUES(1),(2);
CREATE TABLE b(id INTEGER PRIMARY KEY); INSERT INTO b VALUES(1);
CREATE TABLE c(id INTEGER PRIMARY KEY); INSERT INTO c VALUES(2),(3);
CREATE TABLE d(id INTEGER PRIMARY KEY); INSERT INTO d VALUES(1),(2);
SELECT DISTINCT c.id FROM a JOIN d ON d.id=a.id
LEFT JOIN b ON b.id=a.id RIGHT JOIN c ON c.id=a.id ORDER BY c.id;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n3\n")


def test_many_in_constraints_with_a_correlated_selectivity_hint(run_cli):
    # A balanced expression keeps the WHERE clause within the depth limit.
    # These RHS sizes sum to LogEst 32734. The reloaded 1000-row estimate
    # contributes seek cost 33, yielding a candidate at LOGEST_MAX (32767).
    # The final correlated hint makes that candidate survive loop pruning.
    count = 409
    columns = [f"c{i}" for i in range(count)]
    terms = []
    for i, column in enumerate(columns):
        size = {0: 128, 1: 512, 2: 512, 3: 512, 4: 224, 5: 224, 6: 224}.get(i, 256)
        values = ",".join(str(j) for j in range(1, size + 1))
        term = f"f.{column} IN ({values})"
        if i == count - 1:
            correlated_values = ",".join(f"s.id+{j}" for j in range(size))
            term = f"likelihood(f.{column} IN ({correlated_values}),0.000244140625)"
        elif i >= 1:
            term = f"likelihood({term},1.0)"
        terms.append(term)
    while len(terms) > 1:
        terms = [
            f"({terms[i]} AND {terms[i+1]})" if i+1 < len(terms) else terms[i]
            for i in range(0, len(terms), 2)
        ]
    schema = ",".join(f"{column} INTEGER" for column in columns)
    values = ",".join("1" for _ in columns)
    result = run_cli("-batch", ":memory:", timeout=120, stdin=f"""
CREATE TABLE fact({schema},x INTEGER,y INTEGER,z INTEGER);
CREATE INDEX fi ON fact({','.join(columns)});
INSERT INTO fact VALUES({values},1,1,1);
CREATE TABLE dx(id INTEGER PRIMARY KEY); INSERT INTO dx VALUES(1);
CREATE TABLE dy(id INTEGER PRIMARY KEY); INSERT INTO dy VALUES(1);
CREATE TABLE dz(id INTEGER PRIMARY KEY); INSERT INTO dz VALUES(1);
CREATE TABLE special(id INTEGER PRIMARY KEY); INSERT INTO special VALUES(1);
ANALYZE;
DELETE FROM sqlite_stat1 WHERE tbl='fact';
UPDATE sqlite_stat1 SET stat='1000';
INSERT INTO sqlite_stat1 VALUES('fact',NULL,'1000');
ANALYZE sqlite_schema;
EXPLAIN QUERY PLAN SELECT f.c0 FROM fact f JOIN dx ON dx.id=f.x
JOIN dy ON dy.id=f.y JOIN dz ON dz.id=f.z JOIN special s
WHERE {terms[0]};
""")
    assert (result.exit_code, result.stderr) == (0, "")
    assert "SEARCH f USING INDEX fi (" in result.stdout
    assert result.stdout.count("c0=?") == 1
    assert f"c{count-1}=?" in result.stdout

from test_r6_resources import query_policy


# ---- targeted: select__sqlite3ColumnsFromExprList_and11 ----
# SELECT branch probes using the SQLite command-line interface.
SETUP_select__sqlite3ColumnsFromExprList_and11 = """
CREATE TABLE t(a INTEGER, b TEXT);
INSERT INTO t VALUES(1,'one'),(2,'two'),(3,'three');
CREATE TABLE u(a INTEGER, b TEXT);
INSERT INTO u VALUES(2,'two'),(4,'four');
"""


@pytest.mark.parametrize("query,expected", [
    ("CREATE TABLE copied AS SELECT main.t.a,t.b FROM t; "
     "SELECT name FROM pragma_table_info('copied') ORDER BY cid; "
     "SELECT * FROM copied ORDER BY a", "a\nb\n1|one\n2|two\n3|three\n"),
    ("SELECT t.a,u.b FROM t JOIN u ON t.a=u.a", "2|two\n"),
    ("SELECT a FROM t WHERE EXISTS(SELECT 1 FROM u WHERE u.a=t.a)", "2\n"),
    ("SELECT q.a,t.b FROM (SELECT a FROM t UNION ALL SELECT a FROM u) q "
     "JOIN t ON t.a=q.a ORDER BY q.a,t.b", "1|one\n2|two\n2|two\n3|three\n"),
    ("SELECT a,b FROM t UNION SELECT a,b FROM u ORDER BY 1",
     "1|one\n2|two\n3|three\n4|four\n"),
    ("WITH RECURSIVE q(a) AS (VALUES(1) UNION ALL "
     "SELECT a+1 FROM q WHERE a<3) SELECT a FROM q", "1\n2\n3\n"),
    ("WITH RECURSIVE q(a) AS (VALUES(1) UNION "
     "SELECT a+1 FROM q WHERE a<3 ORDER BY 1 DESC) SELECT a FROM q", "1\n2\n3\n"),
    ("SELECT t.a FROM t WHERE t.a=2 AND EXISTS(SELECT 1 FROM "
     "(SELECT a FROM u) q WHERE q.a=t.a AND q.a=2)", "2\n"),
    ("SELECT q.a FROM (SELECT DISTINCT a FROM t) q "
     "WHERE q.a=2 AND q.a>1", "2\n"),
])
def test_select_cli_paths(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3ColumnsFromExprList_and11 + query + ";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_union_order_by_growth_under_heap_limit(run_cli, query_policy):
    # UNION adds missing result columns to ORDER BY. Its fifth term grows
    # the expression list, which can fail under a user-configured heap cap.
    for budget in list(range(0, 16385, 8)) + [1048576]:
        result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=f"""
.bail on
.load {query_policy}
SELECT arm_policy(21,1,{budget});
SELECT 1,2,3,4,5 UNION SELECT 2,3,4,5,6 ORDER BY 1;
""")
        if result.exit_code == 0:
            assert (result.stderr, result.stdout) == (
                "", f"{budget}\n1|2|3|4|5\n2|3|4|5|6\n",
            ), budget
        else:
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, budget


def test_oversized_explicit_view_column_list(run_cli):
    columns = ",".join(f"c{i}" for i in range(32768))
    result = run_cli("-batch", ":memory:", stdin=
                     f"CREATE VIEW v({columns}) AS SELECT 1; SELECT * FROM v;")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "too many columns in result set" in result.stderr


def test_update_from_with_shared_vector_subquery(run_cli):
    # Vector assignment shares its scalar SELECT between expression nodes.
    # A repeated walk sees an already-renumbered correlated t.a reference.
    result = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3ColumnsFromExprList_and11 + """
UPDATE t SET (a,b)=(SELECT u.a+10,upper(u.b) FROM u
                   WHERE u.a=t.a AND u.a=q.a)
FROM (SELECT a FROM u UNION ALL SELECT a FROM u) q WHERE t.a=q.a;
SELECT * FROM t ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|one\n3|three\n12|TWO\n",
    )

import os


# ---- targeted: whereexpr__isLikeOrGlob_and7 ----
# Exercise WHERE-expression planning through the sqlite3 shell.
@pytest.fixture(scope="module")
def delayed_collation_extension(tmp_path_factory):
    directory = tmp_path_factory.mktemp("delayed_collation")
    source = directory / "delayed.c"
    source.write_text(r'''
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
#include <stdlib.h>
#include <string.h>
static int remaining;
static int compare(void *p,int na,const void *a,int nb,const void *b){
  int n=na<nb ? na : nb;
  int c=memcmp(a,b,n);
  return c ? c : na-nb;
}
static void needed(void *p,sqlite3 *db,int encoding,const char *name){
  if(--remaining==0){
    sqlite3_create_collation(db,name,encoding,0,compare);
  }
}
int sqlite3_delayed_init(sqlite3 *db,char **err,const sqlite3_api_routines *api){
  SQLITE_EXTENSION_INIT2(api);
  return sqlite3_create_collation(db,"delayed",SQLITE_UTF8,0,compare);
}
int sqlite3_arm_init(sqlite3 *db,char **err,const sqlite3_api_routines *api){
  SQLITE_EXTENSION_INIT2(api);
  remaining=atoi(getenv("WHEREEXPR_COLLATION_DELAY"));
  int rc=sqlite3_create_collation(db,"delayed",SQLITE_UTF8,0,0);
  if(rc==SQLITE_OK) rc=sqlite3_collation_needed(db,0,needed);
  return rc;
}
''')
    library = directory / "delayed.so"
    repo = Path(__file__).resolve().parents[4]
    built = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo / "src"),
         str(source), "-o", str(library)], capture_output=True, text=True, timeout=30,
    )
    assert built.returncode == 0, built.stderr
    return library


@pytest.mark.parametrize("delay", range(1, 65))
def test_or_planning_with_delayed_collation_registration(
    run_cli, delayed_collation_extension, delay,
):
    # Collation factories are allowed to leave a requested collation
    # unavailable. Register it on a later request while the OR is analyzed.
    result = run_cli("-batch", ":memory:", env={
        **os.environ, "WHEREEXPR_COLLATION_DELAY": str(delay),
    }, stdin=f"""
.load {delayed_collation_extension}
CREATE TABLE t(a TEXT COLLATE delayed); INSERT INTO t VALUES('x');
CREATE TABLE u(b TEXT COLLATE delayed,c TEXT COLLATE delayed);
INSERT INTO u VALUES('x','y');
.load {delayed_collation_extension} sqlite3_arm_init
SELECT count(*) FROM t,u WHERE u.b=t.a OR u.c=t.a;
""")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", "1\n")
    else:
        assert (result.exit_code, result.stdout) == (1, "")
        assert "no such collation sequence: delayed" in result.stderr


def test_text_like_prefix_and_or_collation(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a TEXT,b INTEGER);
CREATE INDEX ta ON t(a COLLATE NOCASE);
INSERT INTO t VALUES('Abc',1),('abc',2),('xyz',3),('a%',4);
SELECT b FROM t WHERE a LIKE 'ab%' ORDER BY b;
SELECT b FROM t WHERE a='ABC' COLLATE NOCASE OR a='XYZ' COLLATE NOCASE ORDER BY b;
SELECT b FROM t WHERE a LIKE 'a\\%%' ESCAPE '\\' ORDER BY b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1\n2\n1\n2\n3\n4\n",
    )


def test_vector_comparisons_and_subquery_usage(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b INTEGER);
CREATE INDEX ti ON t(a,b);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
SELECT a FROM t WHERE (a,b)>(1,10) ORDER BY a;
SELECT a FROM t WHERE (a,b)=(2,20);
SELECT a FROM t WHERE (a,b) IN ((1,10),(3,30)) ORDER BY a;
SELECT a FROM t WHERE a IN (SELECT 2);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "2\n3\n2\n1\n3\n2\n",
    )


@pytest.mark.parametrize("predicate", ["(a,b)=(1,2,3)", "(a,b) IS (SELECT 1)"])
def test_mismatched_row_values_are_rejected(run_cli, predicate):
    result = run_cli("-batch", ":memory:", stdin=
                     "CREATE TABLE t(a,b);\nSELECT a FROM t WHERE " + predicate + ";")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "row value misused" in result.stderr


def test_ordinary_table_cannot_be_called(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE ordinary(a INTEGER);
SELECT * FROM ordinary(1);
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "'ordinary' is not a function" in result.stderr


def test_indexed_join_uses_bloom_filter(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE l(k); INSERT INTO l VALUES(1),(2),(3),(999);
CREATE TABLE r(k INTEGER,v INTEGER); INSERT INTO r VALUES(1,10),(2,0),(3,30);
CREATE INDEX rk ON r(k);
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100 1' WHERE idx='rk';
ANALYZE sqlite_schema;
.eqp on
SELECT l.k,r.v FROM l CROSS JOIN r INDEXED BY rk
WHERE r.k=l.k AND r.v>0 ORDER BY l.k;
""")
    assert (result.exit_code, result.stderr) == (0, "")
    assert "BLOOM FILTER ON r (k=?)" in result.stdout
    assert "SEARCH r USING INDEX rk (k=?)" in result.stdout
    assert result.stdout.endswith("1|10\n3|30\n")


@pytest.mark.parametrize("predicate,expected", [
    ("value IS NOT NULL", "2\n3\n"),
    ("value LIKE '1%'", "1\n10\n"),
    ("value=3 OR value=5", "3\n5\n"),
    ("(value,start) IN ((3,1),(5,1))", "3\n5\n"),
])
def test_virtual_table_limit_with_derived_terms(run_cli, predicate, expected):
    offset = " OFFSET 1" if predicate == "value IS NOT NULL" else ""
    result = run_cli("-batch", ":memory:", stdin=
                     "SELECT value FROM generate_series(1,15) WHERE "
                     + predicate + " LIMIT 2" + offset + ";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_correlated_virtual_limit_checks_commuted_term_parent(run_cli):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="""
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(2),(5),(99);
SELECT a,(SELECT value FROM generate_series(1,10)
          WHERE value=t.a LIMIT 1) FROM t ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "2|2\n5|5\n99|NULL\n",
    )


def test_like_prefix_stops_before_invalid_utf8(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(id INTEGER PRIMARY KEY,a TEXT);
CREATE INDEX ta ON t(a COLLATE NOCASE);
INSERT INTO t VALUES(1,CAST(x'61ff' AS TEXT)),(2,'abc'),(3,'xyz');
.parameter init
INSERT INTO temp.sqlite_parameters VALUES('@p',CAST(x'61ff25' AS TEXT));
SELECT id FROM t WHERE a LIKE @p ORDER BY id;
UPDATE temp.sqlite_parameters SET value=CAST(x'ff25' AS TEXT) WHERE key='@p';
SELECT id FROM t WHERE a LIKE @p ORDER BY id;
SELECT id FROM t WHERE a LIKE '%' ORDER BY id;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1\n1\n2\n3\n",
    )


@pytest.mark.parametrize("budget", range(0, 16385, 64))
def test_not_null_term_expansion_under_heap_limit(run_cli, query_policy, budget):
    # Eight base predicates fill the inline WHERE-term array. Expanding
    # IS NOT NULL must then allocate space for its virtual child term.
    predicates = "a IS NOT NULL AND " + " AND ".join(f"b>={-i}" for i in range(7))
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                     f".bail on\n.load {query_policy}\n"
                     "CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(NULL,20),(3,30);\n"
                     f"SELECT arm_policy(21,1,{budget});\n"
                     f"SELECT count(*),sum(a) FROM t WHERE {predicates};\n")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n2|4\n")
    else:
        assert (result.exit_code, result.stdout) == (1, f"{budget}\n")
        assert "out of memory" in result.stderr

from test_r2_vtab import probe_extension


# ---- targeted: wherecode__filterPullDown_and4 ----
# WHERE code generation exercised through the sqlite3 command-line shell.
def test_independent_bloom_filters(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
.testctrl optimizations -Transitive
CREATE TABLE l(k); INSERT INTO l VALUES(1),(2),(3),(999);
CREATE TABLE u(k INTEGER PRIMARY KEY,v); INSERT INTO u VALUES(1,10),(2,0),(3,30);
CREATE TABLE r(k INTEGER,v); INSERT INTO r VALUES(1,100),(2,200),(3,300);
CREATE INDEX rk ON r(k); ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100' WHERE tbl='u';
UPDATE sqlite_stat1 SET stat='100 1' WHERE tbl='r'; ANALYZE sqlite_schema;
.eqp on
SELECT l.k,u.v,r.v FROM l CROSS JOIN u JOIN r INDEXED BY rk
WHERE u.k=l.k AND r.k=l.k AND u.v>0 AND r.v>0 ORDER BY l.k;
""")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert "BLOOM FILTER ON u (k=?)" in result.stdout
    assert "BLOOM FILTER ON r (k=?)" in result.stdout
    assert result.stdout.endswith("1|10|100\n3|30|300\n")


@pytest.mark.parametrize("columns", ["c,a", "c,c,a,a", "a,a,c,c"])
def test_vector_in_rechecks_unindexed_field(run_cli, columns):
    # Repeated index columns must not consume the same RHS field twice.
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a,b,c);
INSERT INTO t VALUES(1,10,100),(2,20,200),(3,30,300),(1,99,100);
CREATE INDEX ti ON t({columns});
CREATE TABLE rhs(a,b,c);
INSERT INTO rhs VALUES(1,10,100),(2,20,200);
SELECT a,b,c FROM t INDEXED BY ti
WHERE (a,b,c) IN (SELECT a,b,c FROM rhs ORDER BY 1,3,2) ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|10|100\n2|20|200\n",
    )


@pytest.mark.parametrize("query,expected", [
    ("SELECT a,b FROM v WHERE a IN (1,3,5,NULL) AND b IN (10,20,30) "
     "ORDER BY a", "1|10\n3|30\n"),
    ("SELECT a,b FROM v WHERE (a,b) IN (VALUES(1,10),(3,30),(5,99)) "
     "ORDER BY a", "1|10\n3|30\n"),
    ("CREATE TABLE rhs(k INTEGER PRIMARY KEY); INSERT INTO rhs VALUES(1),(3); "
     "SELECT a,b FROM v WHERE rowid IN (SELECT k FROM rhs) ORDER BY a",
     "1|10\n3|30\n"),
])
def test_virtual_table_in_constraints_are_rechecked(
    run_cli, probe_extension, query, expected
):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe(0);
{query};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("mode", [100, 101, 102])
def test_virtual_table_invalid_constraint_arguments_are_rejected(
    run_cli, probe_extension, mode
):
    # Out-of-range, duplicate, and noncontiguous xBestIndex argvIndex values
    # fail preparation before a null constraint can reach loop generation.
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe({mode});
SELECT a FROM v WHERE a=1 AND b=10;
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "v.xBestIndex malfunction" in result.stderr


def test_left_join_where_is_null_preserves_unmatched_rows(run_cli):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="""
CREATE TABLE l(a); INSERT INTO l VALUES(1),(2),(3);
CREATE TABLE r(a,b); INSERT INTO r VALUES(1,10),(1,NULL),(2,20);
CREATE INDEX ri ON r(a,b);
SELECT l.a,r.b FROM l LEFT JOIN r INDEXED BY ri ON r.a=l.a
WHERE r.b IS NULL ORDER BY l.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|NULL\n3|NULL\n",
    )


def test_skip_scan_bloom_filter_keeps_each_prefix(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
.testctrl optimizations -Transitive
CREATE TABLE l(k); INSERT INTO l VALUES(1),(2),(3),(999);
CREATE TABLE u(k INTEGER PRIMARY KEY,v); INSERT INTO u VALUES(1,10),(2,0),(3,30);
CREATE TABLE r(prefix INTEGER,k INTEGER,v);
INSERT INTO r VALUES(10,1,100),(20,1,101),(10,2,200),(20,3,300);
CREATE INDEX rk ON r(prefix,k); ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100' WHERE tbl='u';
UPDATE sqlite_stat1 SET stat='100 50 1' WHERE tbl='r'; ANALYZE sqlite_schema;
.eqp on
SELECT l.k,u.v,r.v FROM l CROSS JOIN u JOIN r INDEXED BY rk
WHERE u.k=l.k AND r.k=l.k AND u.v>0 AND r.v>0 ORDER BY l.k,r.v;
""")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert "BLOOM FILTER ON r (k=?)" in result.stdout
    assert "SEARCH r USING INDEX rk (ANY(prefix) AND k=?)" in result.stdout
    assert result.stdout.endswith("1|10|100\n1|10|101\n3|30|300\n")


def test_expression_index_falls_back_to_table_column(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
.testctrl optimizations -IndexedExpr
CREATE TABLE t(a INTEGER); INSERT INTO t VALUES(-1),(2),(-3);
CREATE INDEX ti ON t(abs(a));
SELECT abs(a) FROM t INDEXED BY ti ORDER BY abs(a);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "+All -IndexedExpr\n1\n2\n3\n",
    )


def test_explain_query_plan_in_trigger_uses_top_level_parse(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE input(k); CREATE TABLE lookup(k INTEGER PRIMARY KEY,v);
CREATE TABLE output(v);
INSERT INTO lookup VALUES(1,'one'),(2,'two');
CREATE TRIGGER copy_value AFTER INSERT ON input BEGIN
  INSERT INTO output SELECT v FROM lookup WHERE k=new.k;
END;
.eqp trigger
INSERT INTO input VALUES(2);
.eqp off
SELECT v FROM output;
""")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == (
        "TRIGGER copy_value\n"
        "`--SEARCH lookup USING INTEGER PRIMARY KEY (rowid=?)\n"
        "two\n"
    )


@pytest.mark.parametrize("on", [
    "r.a=l.a AND r.b BETWEEN 10 AND 30",
    "(r.a,r.b) IN (SELECT l.a,l.a*10)",
    "r.a=l.a OR r.b=l.a*10",
])
def test_left_join_derived_on_terms_keep_join_markings(run_cli, on):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
CREATE TABLE l(a); INSERT INTO l VALUES(1),(2),(3);
CREATE TABLE r(a,b); INSERT INTO r VALUES(1,10),(2,20);
CREATE INDEX ra ON r(a); CREATE INDEX rb ON r(b); CREATE INDEX rab ON r(a,b);
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000 1' WHERE idx IN ('ra','rb');
UPDATE sqlite_stat1 SET stat='1000000 1 1' WHERE idx='rab';
ANALYZE sqlite_schema;
SELECT l.a,r.b FROM l LEFT JOIN r ON {on}
WHERE r.b IS NULL OR r.b=10 ORDER BY l.a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|10\n3|NULL\n",
    )

# ---- targeted: window__sqlite3WindowRewrite_and5 ----
# Window planner and frame behavior exercised through the sqlite3 shell.
"""Window planner and frame behavior exercised through the sqlite3 shell."""


def test_window_rewrites_correlated_column_in_join_on(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a); INSERT INTO t VALUES(1),(2),(3);
CREATE TABLE u(a,b); INSERT INTO u VALUES(1,10),(2,20),(3,30);
CREATE TABLE v(a); INSERT INTO v VALUES(1),(2),(3);
SELECT t.a,row_number() OVER (ORDER BY t.a),
       (SELECT u.b FROM u JOIN v ON u.a=v.a AND v.a=t.a)
FROM t ORDER BY t.a;
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "1|1|10\n2|2|20\n3|3|30\n", "",
    )


def test_last_value_sliding_frame_and_shared_window(run_cli):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,NULL),(3,30),(4,40);
CREATE VIEW sliding AS
SELECT a,last_value(b) OVER w AS last,sum(b) OVER w AS total
FROM t WINDOW w AS (ORDER BY a ROWS BETWEEN CURRENT ROW AND CURRENT ROW);
SELECT a,last,total FROM sliding ORDER BY a;
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "1|10|10\n2|NULL|NULL\n3|30|30\n4|40|40\n", "",
    )


def test_rename_trigger_with_window_in_when(run_cli):
    # Trigger expressions are resolved for renaming before they are compiled
    # for execution. The WHEN context has no SELECT to own this window.
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a);
CREATE TRIGGER tr AFTER INSERT ON t WHEN row_number() OVER () BEGIN
  SELECT new.a;
END;
ALTER TABLE t RENAME COLUMN a TO b;
SELECT sql FROM sqlite_schema WHERE name='tr';
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0,
        "CREATE TRIGGER tr AFTER INSERT ON t WHEN row_number() OVER () BEGIN\n"
        "  SELECT new.b;\nEND\n",
        "",
    )


def test_renamed_window_view_materialized_reuse_and_compound_select(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20),(3,30);
CREATE VIEW v AS SELECT a AS id,row_number() OVER (ORDER BY a) AS n,
                       sum(b) OVER () AS total FROM t;
ALTER TABLE t RENAME COLUMN a TO key;
WITH w AS MATERIALIZED (SELECT * FROM v)
SELECT x.id,x.n,y.total FROM w AS x JOIN w AS y USING(id)
UNION ALL
SELECT key,row_number() OVER (ORDER BY key),sum(b) OVER () FROM t
ORDER BY 1,2;
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "1|1|60\n1|1|60\n2|2|60\n2|2|60\n3|3|60\n3|3|60\n", "",
    )

# ---- targeted: select__clearSelect_and3 ----
# SELECT cleanup and constant propagation through the SQLite shell.
def test_constant_propagation_preserves_blob_storage_and_integer_affinity(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(raw BLOB, number INTEGER);
INSERT INTO t VALUES(10.0,10),(10,10),('10',10),(11,11);
SELECT typeof(raw),number FROM t
 WHERE raw=10 AND number=10 AND raw LIKE '10' AND number LIKE '10';
SELECT typeof(raw),number FROM t
 WHERE raw=10 AND number=10 AND number=raw ORDER BY typeof(raw);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "integer|10\ninteger|10\nreal|10\n"
    )


@pytest.mark.parametrize("budget", [*range(0, 2049, 8), 65536])
def test_constant_rewrite_with_heap_limit(run_cli, query_policy, budget):
    # The imported extension uses public authorizer/heap-limit APIs. Arm
    # the limit at SELECT compilation, after parsing; disable lookaside so
    # the small allocations that duplicate propagated constants use the heap.
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
        f".bail on\n.load {query_policy}\n"
        "CREATE TABLE t(a BLOB,b INTEGER); INSERT INTO t VALUES(10.0,10);\n"
        f"SELECT arm_policy(21,1,{budget});\n"
        "SELECT count(*) FROM t WHERE a=10 AND b=10 AND a=b;\n")
    if budget == 65536:
        assert (result.exit_code, result.stderr, result.stdout) == (0, "", "65536\n1\n")
    elif result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n1\n")
    else:
        assert (result.exit_code, result.stdout) == (1, f"{budget}\n")
        assert "out of memory" in result.stderr


def test_cleanup_of_windows_in_omitted_subquery_order_by(run_cli):
    # The outer ordering makes the inner ORDER BY redundant. Its window
    # expressions are retained for deferred deletion after SELECT cleanup.
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,10),(2,20),(3,30);
SELECT a FROM (
 SELECT a FROM t ORDER BY sum(b) OVER (),row_number() OVER ()
) ORDER BY a DESC;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "3\n2\n1\n")

# ---- targeted: where__whereRightSubexprIsColumn_and7 ----
# WHERE planner boundary cases exercised through the sqlite3 shell.
def test_equivalent_columns_and_distinct_unique_key(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER NOT NULL,b INTEGER NOT NULL);
CREATE UNIQUE INDEX tab ON t(a,b);
INSERT INTO t VALUES(1,10),(2,20),(3,30);
SELECT a,b FROM t WHERE a=b AND a=1;
SELECT DISTINCT likely(a) COLLATE BINARY,b FROM t ORDER BY a;
SELECT DISTINCT a+0,a,b FROM t WHERE a=b/10 ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|10\n2|20\n3|30\n1|1|10\n2|2|20\n3|3|30\n",
    )


@pytest.mark.parametrize("join,expected", [
    ("LEFT", "1|10\n2|NULL\n"),
    ("RIGHT", "1|10\nNULL|30\n"),
    ("FULL", "1|10\n2|NULL\nNULL|30\n"),
])
def test_outer_join_constraints_keep_unmatched_rows(run_cli, join, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
CREATE TABLE l(k INTEGER); INSERT INTO l VALUES(1),(2);
CREATE TABLE r(k INTEGER,v INTEGER); INSERT INTO r VALUES(1,10),(3,30);
CREATE INDEX rk ON r(k);
SELECT l.k,r.v FROM l {join} JOIN r ON r.k=l.k
ORDER BY coalesce(l.k,r.k);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_independent_bloom_filters_with_later_join_level(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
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
""")
    assert (result.exit_code, result.stderr) == (0, "")
    assert "BLOOM FILTER ON u (k=?)" in result.stdout
    assert "BLOOM FILTER ON r (k=?)" in result.stdout
    assert result.stdout.endswith("1|10|100\n3|30|300\n")


@pytest.mark.parametrize("comparison", [
    "r.k=l.k COLLATE absent", "r.k COLLATE absent=l.k",
    "r.k=1 COLLATE absent", "r.k COLLATE absent=1",
])
def test_automatic_index_with_missing_collation_reports_error(run_cli, comparison):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE l(k INTEGER); INSERT INTO l VALUES(1),(2),(3);
CREATE TABLE r(k INTEGER,v TEXT); INSERT INTO r VALUES(1,'one'),(3,'three');
SELECT r.v FROM l CROSS JOIN r WHERE {comparison};
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "no such collation sequence: absent" in result.stderr


def test_expression_index_falls_back_to_table_payload(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b TEXT);
INSERT INTO t VALUES(-1,'one'),(2,'two'),(-3,'three');
CREATE INDEX ta ON t(abs(a));
SELECT abs(a),b FROM t INDEXED BY ta WHERE abs(a)>1 ORDER BY abs(a);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "2|two\n3|three\n",
    )


def test_offset_of_column_implied_by_partial_index_reports_planner_error(run_cli):
    # The partial-index predicate supplies a's value, so the planner treats
    # ti as covering. sqlite_offset(a) still needs a physical table column,
    # which cannot be translated to this index's b and rowid fields.
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER,b TEXT);
INSERT INTO t VALUES(1,'one'),(2,'two'),(1,'three');
CREATE INDEX ti ON t(b) WHERE a=1;
SELECT sqlite_offset(a) FROM t INDEXED BY ti WHERE a=1;
""")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "internal query planner error (2)" in result.stderr
