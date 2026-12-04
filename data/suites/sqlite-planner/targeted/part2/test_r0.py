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

# ---- targeted: select__sqlite3Select_and11 ----
# Targeted SELECT planner behavior through the sqlite3 command line.
SETUP_select__sqlite3Select_and11 = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
"""

CASES = [
    ("SELECT DISTINCT a+1,a+1,a FROM t ORDER BY a+1,a+1,a", "2|2|1\n3|3|2\n4|4|3\n"),
    ("SELECT a,sum(b) FILTER(WHERE b>0) FROM t GROUP BY a ORDER BY a", "1|10\n2|20\n3|30\n"),
    ("SELECT json_group_array(DISTINCT a ORDER BY a) FROM t", "[1,2,3]\n"),
    ("SELECT json_group_array(a ORDER BY a) FROM t", "[1,2,3]\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM u ORDER BY 1", "1\n2\n2\n3\n4\n"),
    ("SELECT a FROM t UNION SELECT row_number() OVER (ORDER BY a) FROM u ORDER BY 1", "1\n2\n3\n"),
    ("SELECT a FROM t UNION SELECT a FROM u ORDER BY 1 COLLATE NOCASE", "1\n2\n3\n4\n"),
    ("SELECT count(*) FROM (SELECT a FROM t LIMIT 2) x JOIN (t y JOIN u x USING(a)) ON 1", "2\n"),
    ("SELECT count(*) FROM t LEFT JOIN (t x JOIN u USING(a)) ON t.a=x.a", "3\n"),
    ("SELECT 42 WHERE 1=1 AND 2=2", "42\n"),
    ("SELECT DISTINCT q.k,q.k FROM t LEFT JOIN (SELECT a,a+10 AS k FROM u) q ON q.a=t.a ORDER BY q.k,q.k", "NULL|NULL\n12|12\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t) SELECT x.a FROM q x,q y WHERE x.a=y.a ORDER BY x.a", "1\n2\n3\n"),
    ("SELECT (WITH q AS MATERIALIZED (SELECT a FROM u WHERE u.a=t.a) SELECT count(*) FROM q) FROM t ORDER BY a", "0\n1\n0\n"),
]

@pytest.mark.parametrize("query,expected", CASES)
def test_select_shapes(run_cli, query, expected):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP_select__sqlite3Select_and11+query+";")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


def test_rename_view_with_parenthesized_using_join(run_cli):
    r = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE l(a,b); INSERT INTO l VALUES(2,20);
CREATE TABLE r(a,c); INSERT INTO r VALUES(2,'y');
CREATE VIEW v AS SELECT * FROM (l JOIN r USING(a)) AS pair;
ALTER TABLE l RENAME COLUMN b TO bb;
SELECT * FROM v;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "2|20|y\n")


@pytest.mark.parametrize("query,expected", [
    ("UPDATE t AS x SET b=y.b FROM t AS y WHERE x.a=y.a; SELECT b FROM t ORDER BY a", "10\n20\n30\n"),
    ("SELECT DISTINCT a+1,a+1 FROM t ORDER BY 1,1", "2|2\n3|3\n4|4\n"),
    ("SELECT DISTINCT a+1,a+1 FROM t ORDER BY 1,2,1", "2|2\n3|3\n4|4\n"),
    ("SELECT DISTINCT a+1 FROM t ORDER BY 1,1", "2\n3\n4\n"),
    ("SELECT a FROM t UNION SELECT a FROM u UNION ALL SELECT a+10 FROM t ORDER BY 1", "1\n2\n3\n4\n11\n12\n13\n"),
    ("SELECT a FROM t UNION ALL SELECT a FROM u UNION SELECT a+10 FROM t ORDER BY 1", "1\n2\n3\n4\n11\n12\n13\n"),
    ("SELECT a FROM t UNION SELECT a FROM u UNION ALL SELECT a+10 FROM t ORDER BY 1 COLLATE BINARY", "1\n2\n3\n4\n11\n12\n13\n"),
    ("SELECT t.a FROM t LEFT JOIN (t x JOIN u USING(a)) ON t.a=x.a ORDER BY t.a", "1\n2\n3\n"),
])
def test_more_shapes(run_cli, query, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+query+";")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


def test_explain_distinct_sort(run_cli):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+
                "EXPLAIN QUERY PLAN SELECT DISTINCT b FROM t ORDER BY b;")
    assert r.exit_code == 0
    assert r.stderr == ""
    assert "USE TEMP B-TREE FOR DISTINCT" in r.stdout


def test_union_all_with_compound_with_clause(run_cli):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+"""
WITH unused AS (SELECT 1 UNION SELECT 2)
SELECT a FROM t UNION ALL SELECT a FROM u ORDER BY 1;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "1\n2\n2\n3\n4\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT a+1 FROM t GROUP BY 1,1 ORDER BY 1", "2\n3\n4\n"),
    ("SELECT a+1 AS k FROM t GROUP BY k,k ORDER BY 1", "2\n3\n4\n"),
    ("SELECT a+1,sum(b) FROM t GROUP BY 1,1 ORDER BY 1", "2|10\n3|20\n4|30\n"),
])
def test_repeated_group_column(run_cli, query, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+query+";")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


# These budgets are user-requested hard limits, armed at SELECT authorization
# so parsing and schema setup do not consume the compilation budget.
@pytest.mark.parametrize("query,expected", [
    ("SELECT count(*) FROM (t JOIN u USING(a)) AS pair", "1\n"),
])
def test_select_heap_boundaries(run_cli, query_policy, query, expected):
    for budget in range(0, 16385, 8):
        r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                    f".bail on\n.load {query_policy}\n"+SETUP_select__sqlite3Select_and11+
                    f"SELECT arm_policy(21,1,{budget});\n{query};\n")
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ("", f"{budget}\n"+expected), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f"{budget}\n"), budget
            assert ("out of memory" in r.stderr or
                    "unable to open a temporary database file for storing temporary tables (7)" in r.stderr), budget


def test_explain_distinct_and_group_sort(run_cli):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+
                "EXPLAIN QUERY PLAN SELECT DISTINCT a,sum(b) FROM t GROUP BY a;")
    assert r.exit_code == 0
    assert r.stderr == ""
    assert "USE TEMP B-TREE FOR GROUP BY" in r.stdout
    assert "USE TEMP B-TREE FOR DISTINCT" in r.stdout


def test_recursive_cte_in_schema_view(run_cli):
    r = run_cli("-batch", ":memory:", stdin="""
CREATE VIEW v AS WITH RECURSIVE q(x) AS (
 VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<3
) SELECT x FROM q;
SELECT x FROM v ORDER BY x;
ALTER TABLE v RENAME TO vv;
""")
    assert r.exit_code == 1
    assert r.stdout == "1\n2\n3\n"
    assert "view v may not be altered" in r.stderr


def test_indexed_expression_inside_nullable_aggregate_argument(run_cli):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP_select__sqlite3Select_and11+"""
CREATE INDEX ux ON u(a+1);
SELECT t.a,sum(q.k) FROM t LEFT JOIN
 (SELECT a,a+1 AS k FROM u INDEXED BY ux) q ON q.a=t.a
GROUP BY t.a ORDER BY t.a;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "1|NULL\n2|3\n3|NULL\n")


def test_rename_column_in_with_and_nested_from_view(run_cli):
    r = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE l(a,b); INSERT INTO l VALUES(2,20);
CREATE TABLE r(a,c); INSERT INTO r VALUES(2,'y');
CREATE VIEW v AS WITH q AS (SELECT * FROM (l JOIN r USING(a)) AS pair)
 SELECT * FROM q;
ALTER TABLE l RENAME COLUMN b TO bb;
SELECT * FROM v;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "2|20|y\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT q.k,sum(t.b) FROM t LEFT JOIN (SELECT a,(SELECT a+1) k FROM u) q ON q.a=t.a", "|60\n"),
])
def test_additional_heap_boundaries(run_cli, query_policy, query, expected):
    for budget in range(0, 24577, 8):
        r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                    f".bail on\n.load {query_policy}\n"+SETUP_select__sqlite3Select_and11+
                    f"SELECT arm_policy(21,1,{budget});\n{query};\n")
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ("", f"{budget}\n"+expected), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f"{budget}\n"), budget
            assert ("out of memory" in r.stderr or
                    "unable to open a temporary database file for storing temporary tables (7)" in r.stderr), budget


def test_nested_join_materialization_with_no_used_columns(run_cli):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+
                "SELECT count(*) FROM t LEFT JOIN (t x JOIN u USING(a)) ON 1;")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "3\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT row_number() OVER (), (SELECT a FROM t UNION SELECT a FROM u ORDER BY 1 LIMIT 1) FROM t", "1|1\n2|1\n3|1\n"),
    ("SELECT sum((SELECT a FROM t UNION SELECT a FROM u ORDER BY 1 LIMIT 1)) OVER () FROM t", "3\n3\n3\n"),
    ("SELECT row_number() OVER (ORDER BY a) FROM (SELECT a FROM t UNION SELECT a FROM u ORDER BY 1)", "1\n2\n3\n4\n"),
])
def test_window_revisits_resolved_ordered_compound(run_cli, query, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+query+";")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM t WHERE EXISTS(WITH q AS MATERIALIZED (SELECT a FROM u) SELECT 1 FROM q WHERE q.a=t.a) ORDER BY a", "2\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t) SELECT (SELECT a FROM q ORDER BY a LIMIT 1) AS x FROM t GROUP BY x ORDER BY x", "1\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM t) SELECT (SELECT a FROM q ORDER BY a LIMIT 1) AS x FROM t WHERE x>0 ORDER BY x", "1\n1\n1\n"),
])
def test_copied_cte_subqueries(run_cli, query, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP_select__sqlite3Select_and11+query+";")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


@pytest.mark.parametrize("width", [32, 128])
def test_exists_cursor_map_under_heap_pressure(run_cli, query_policy, width):
    # Each retained scalar subquery allocates a cursor before EXISTS rewriting.
    columns = ",".join(["sum(t.a)"]+["(SELECT count(*) FROM u)"]*width)
    query = (f"SELECT {columns} FROM t WHERE "
             "EXISTS(SELECT 1 FROM u WHERE t.a=u.a) AND "
             "EXISTS(SELECT 1 FROM u WHERE t.b=u.b)")
    expected = "|".join(["2"]*(width+1))+"\n"
    for budget in range(0, 65537, 32):
        r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                    f".bail on\n.load {query_policy}\n"+SETUP_select__sqlite3Select_and11+
                    f"SELECT arm_policy(21,1,{budget});\n{query};\n")
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ("", f"{budget}\n"+expected), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f"{budget}\n"), budget
            assert ("out of memory" in r.stderr or
                    "unable to open a temporary database file for storing temporary tables (7)" in r.stderr), budget


def test_wide_flattened_union_cursor_map_heap_boundaries(run_cli, query_policy):
    columns = ",".join(["q.a"]+["(SELECT count(*) FROM u)"]*64)
    query = (f"CREATE TABLE saved AS SELECT {columns} FROM "
             "(SELECT a FROM t UNION ALL SELECT a FROM u) q,t WHERE q.a=t.a")
    for budget in range(0, 65537, 16):
        r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                    f".bail on\n.load {query_policy}\n"+SETUP_select__sqlite3Select_and11+
                    f"SELECT arm_policy(21,1,{budget});\n{query};\n"
                    "SELECT count(*) FROM saved;\n")
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ("", f"{budget}\n4\n"), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in r.stderr, budget


@pytest.mark.parametrize("width", [64])
def test_rename_large_with_cleanup_under_heap_limit(run_cli, query_policy, width):
    terms = ",".join(f"q{i} AS (SELECT a,b,b+{i} AS c FROM l)" for i in range(width))
    schema = ("CREATE TABLE l(a,b); INSERT INTO l VALUES(2,20);\n"
              f"CREATE VIEW v AS WITH {terms} SELECT a,b FROM l;\n")
    for budget in list(range(262144, 720897, 256))+[1048576]:
        r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                    f".bail on\n.load {query_policy}\n"+schema+
                    f"SELECT arm_policy(26,1,{budget});\n"
                    "ALTER TABLE l RENAME COLUMN b TO bb;\nSELECT * FROM v;\n")
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ("", f"{budget}\n2|20\n"), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f"{budget}\n"), budget
            assert ("out of memory" in r.stderr or
                    "unable to open a temporary database file for storing temporary tables (7)" in r.stderr), budget

# ---- targeted: select__substExpr_and10 ----
# SELECT regressions exercised through the SQLite command-line shell.
SETUP_select__substExpr_and10 = """
CREATE TABLE t(a INTEGER,b TEXT COLLATE NOCASE);
INSERT INTO t VALUES(1,'z'),(2,'A'),(3,'m');
CREATE TABLE u(a INTEGER,b TEXT COLLATE RTRIM);
INSERT INTO u VALUES(2,'a'),(4,'w');
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT (VALUES(17),(29),(41))", "17\n"),
    ("SELECT rowid FROM (SELECT rowid FROM t) ORDER BY rowid", "1\n2\n3\n"),
    ("SELECT q.b FROM (SELECT b FROM t UNION ALL SELECT b FROM u) q ORDER BY 1",
     "A\na\nm\nw\nz\n"),
    ("SELECT q.b FROM (SELECT b COLLATE BINARY AS b FROM t) q ORDER BY 1",
     "A\nm\nz\n"),
    ("SELECT t.a,q.k FROM t LEFT JOIN (SELECT a,59 AS k FROM u) q "
     "ON t.a=q.a ORDER BY t.a", "1|NULL\n2|59\n3|NULL\n"),
    ("SELECT t.a,q.b FROM t LEFT JOIN (SELECT a,b FROM u) q "
     "ON t.a=q.a ORDER BY t.a", "1|NULL\n2|a\n3|NULL\n"),
    ("SELECT t.a,(SELECT q.k FROM u AS x "
     "LEFT JOIN (SELECT t.a AS k FROM u) q ON x.a=t.a LIMIT 1) "
     "FROM t ORDER BY t.a", "1|NULL\n2|2\n3|NULL\n"),
    ("SELECT t.a,q.k,r.k FROM t "
     "LEFT JOIN (SELECT a,59 AS k FROM u) q ON t.a=q.a "
     "LEFT JOIN (SELECT a,77 AS k FROM u) r ON t.a=r.a ORDER BY t.a",
     "1|NULL|NULL\n2|59|77\n3|NULL|NULL\n"),
    ("SELECT t.a,q.k,z.a FROM t "
     "LEFT JOIN (SELECT a,59 AS k FROM u) q ON t.a=q.a "
     "JOIN (SELECT a FROM t UNION ALL SELECT a FROM u) z ON z.a=t.a "
     "ORDER BY 1,3", "1|NULL|1\n2|59|2\n2|59|2\n3|NULL|3\n"),
    ("SELECT x.a FROM t x LEFT JOIN u ON u.a=x.a "
     "WHERE u.a>0 AND coalesce(random(),0) IS NOT NULL ORDER BY 1", "2\n"),
    ("WITH RECURSIVE q(x) AS (SELECT 1 UNION SELECT 2 UNION ALL "
     "SELECT x+2 FROM q WHERE x<4 ORDER BY 1) SELECT x FROM q",
     "1\n2\n3\n4\n5\n"),
    ("WITH q AS MATERIALIZED (SELECT a FROM (SELECT a FROM t ORDER BY b) "
     "UNION ALL SELECT a FROM u) SELECT group_concat(a,',') FROM q",
     "2,3,1,2,4\n"),
])
def test_select_results_select__substExpr_and10(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:",
                     stdin=SETUP_select__substExpr_and10 + query + ";\n")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_vector_in_values_plan_and_results(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
EXPLAIN QUERY PLAN SELECT (1,2) IN ((1,2),(3,4));
SELECT (1,2) IN ((1,2),(3,4)), (5,6) IN ((1,2),(3,4));
""")
    assert result.exit_code == 0
    assert result.stderr == ""
    assert "SCAN 2 CONSTANT ROWS" in result.stdout
    assert result.stdout.endswith("1|0\n")


def test_scalar_values_with_with_clause_returns_first_row(run_cli):
    # WITH makes VALUES retain its compound representation during parsing.
    query = "WITH unused AS (SELECT 1) SELECT (VALUES(17),(29),(41));"
    result = run_cli("-batch", ":memory:", stdin=
                     "EXPLAIN QUERY PLAN " + query + "\n" + query)
    assert result.exit_code == 0
    assert result.stderr == ""
    assert "SCAN 1 CONSTANT ROW" in result.stdout
    assert result.stdout.endswith("17\n")


def test_distinct_constant_removes_its_explain_opcode(run_cli):
    result = run_cli("-batch", ":memory:", stdin=".eqp full\nSELECT DISTINCT 1;\n")
    assert result.exit_code == 0
    assert result.stderr == ""
    assert "Null" in result.stdout
    assert result.stdout.endswith("1\n")


def test_nested_join_exposes_implicit_rowid_name(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP_select__substExpr_and10 + """
CREATE TABLE copied AS SELECT t.rowid,u.rowid FROM (t JOIN u USING(a));
SELECT name FROM pragma_table_info('copied') ORDER BY cid;
SELECT * FROM copied;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "rowid\nrowid:1\n2|1\n",
    )


def test_ordered_distinct_with_query_plan(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP_select__substExpr_and10 + """
CREATE INDEX ta ON t(a);
.eqp on
SELECT DISTINCT a FROM t ORDER BY a+0;
""")
    assert result.exit_code == 0
    assert result.stderr == ""
    assert "USING COVERING INDEX ta" in result.stdout
    assert result.stdout.endswith("1\n2\n3\n")


def test_partial_order_sort_with_heap_limits(run_cli, query_policy):
    # An index supplies the first ORDER BY term; the sorter handles the rest.
    setup = SETUP_select__substExpr_and10 + "CREATE INDEX ta ON t(a);\n"
    for budget in list(range(0, 16385, 32)) + [1048576]:
        result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                         f".bail on\n.load {query_policy}\n" + setup +
                         f"SELECT arm_policy(21,1,{budget});\n"
                         "SELECT a,b FROM t INDEXED BY ta ORDER BY a,lower(b);\n")
        if result.exit_code == 0:
            assert (result.stderr, result.stdout) == (
                "", f"{budget}\n1|z\n2|A\n3|m\n",
            ), budget
        else:
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, (budget, result.stderr)

from test_r2_vtab import SOURCE


# ---- targeted: where__whereLoopAddOr_and11 ----
# Targeted WHERE planner regressions through the sqlite3 command line.
SETUP_where__whereLoopAddOr_and11 = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE INDEX tx ON t(abs(b));
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM t WHERE c NOT LIKE 'x%' ORDER BY a", "2\n3\n"),
    ("SELECT a FROM t WHERE c NOT GLOB 'x*' ORDER BY a", "2\n3\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 3) q ORDER BY abs(a)", "1\n2\n3\n"),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 3) q ORDER BY a", "1\n2\n3\n"),
    ("SELECT x.a,(SELECT b FROM t WHERE rowid=x.a) FROM u x ORDER BY x.a", "2|20\n4|\n"),
    ("SELECT x.a FROM t x CROSS JOIN u y WHERE x.rowid=y.a ORDER BY (SELECT 1),x.a", "2\n"),
    ("SELECT x.a FROM t x CROSS JOIN u y WHERE x.rowid=y.a ORDER BY random() IS NULL,x.a", "2\n"),
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a=u.a ORDER BY u.a", "2|2\n|4\n"),
    ("SELECT t.a,q.a FROM t LEFT JOIN (SELECT a FROM u LIMIT 2) q ON q.a=t.a ORDER BY t.a", "1|\n2|2\n3|\n"),
    ("UPDATE t SET c='changed' WHERE a=2 RETURNING c", "changed\n"),
    ("DELETE FROM t WHERE a=2; SELECT group_concat(a) FROM t", "1,3\n"),
    ("DELETE FROM t WHERE a IN (SELECT a FROM u); SELECT group_concat(a) FROM t", "1,3\n"),
])
def test_planner_shapes(run_cli, query, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP_where__whereLoopAddOr_and11+query+";\n")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


@pytest.mark.parametrize("predicate", ["a=2", "b IS NOT NULL", "b>0", "b BETWEEN 10 AND 30"])
def test_partial_index_implications(run_cli, predicate):
    r = run_cli("-batch", ":memory:", stdin=SETUP_where__whereLoopAddOr_and11+f"""
CREATE INDEX partial_a ON t(a) WHERE 1;
CREATE INDEX partial_b ON t(b) WHERE b IS NOT NULL;
SELECT a FROM t WHERE {predicate} ORDER BY a;
""")
    expected = "2\n" if predicate == "a=2" else "1\n2\n3\n"
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


@pytest.mark.parametrize("mode", [0,106,107])
def test_virtual_or_plan_error(run_cli, probe_extension, mode):
    r = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe({mode});
SELECT sum(a) FROM v WHERE a=1 OR b=20;
""")
    if mode == 0:
        assert (r.exit_code, r.stderr, r.stdout) == (0, "", "3\n")
    else:
        assert (r.exit_code, r.stdout) == (1, "")
        assert ("out of memory" if mode == 106 else "SQL logic error") in r.stderr


@pytest.mark.parametrize("query,expected", [
    ("SELECT sum(a) FROM t WHERE a=1 OR b=20 OR (a>2 AND b>20)", "6\n"),
    ("SELECT sum(abs(b)) FROM t INDEXED BY tx WHERE abs(b)>0", "60\n"),
    ("SELECT sum(u.a) FROM t RIGHT JOIN u ON t.a=u.a", "6\n"),
])
def test_planner_heap_boundaries(run_cli, query_policy, query, expected):
    for budget in list(range(0,24577,8))+[1048576]:
        r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                    f".bail on\n.load {query_policy}\n"+SETUP_where__whereLoopAddOr_and11+
                    f"SELECT arm_policy(21,1,{budget});\n{query};\n")
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ("", f"{budget}\n"+expected), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in r.stderr, (budget, r.stderr)


@pytest.fixture(scope="module")
def or_error_extension(tmp_path_factory):
    directory = tmp_path_factory.mktemp("or_error")
    source = directory / "branchprobe.c"
    source.write_text("#include <stdio.h>\n" + SOURCE.replace(
        "if(mode==107)return SQLITE_ERROR;",
        "if(mode==107 && p->nConstraint==1)return SQLITE_ERROR;"))
    library = directory / "branchprobe.so"
    repo = Path(__file__).resolve().parents[4]
    build = subprocess.run(["cc", "-shared", "-fPIC", "-I", str(repo),
                            "-I", str(repo / "src"), str(source), "-o", str(library)],
                           capture_output=True, text=True, timeout=30)
    assert build.returncode == 0, build.stderr
    return library


def test_virtual_error_in_or_subplan(run_cli, or_error_extension):
    r = run_cli("-batch", ":memory:", stdin=f"""
.load {or_error_extension}
CREATE VIRTUAL TABLE v USING branchprobe(107);
SELECT sum(a) FROM v WHERE (a=1 OR b=20) AND c='X';
""")
    assert (r.exit_code, r.stdout) == (1, "")
    assert "SQL logic error" in r.stderr


def test_virtual_distinct_prerequisites_without_in(run_cli, probe_extension):
    r = run_cli("-batch", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe;
CREATE TABLE l(x); INSERT INTO l VALUES(2);
CREATE TABLE r(y); INSERT INTO r VALUES(20);
SELECT v.a FROM v,l,r WHERE v.a IN (l.x,3) AND v.b=r.y;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "2\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT a,sum(a) FROM (SELECT a FROM t ORDER BY a LIMIT 3) GROUP BY a ORDER BY a", "1|1\n2|2\n3|3\n"),
    ("SELECT a,sum(a) FROM (SELECT a FROM t ORDER BY a LIMIT 3) GROUP BY a", "1|1\n2|2\n3|3\n"),
    ("SELECT a FROM t ORDER BY rowid,2+3", "1\n2\n3\n"),
    ("SELECT a FROM t ORDER BY rowid,'fixed'", "1\n2\n3\n"),
    ("SELECT a FROM t ORDER BY rowid,?1", "1\n2\n3\n"),
    ("SELECT x.a,(SELECT b FROM t WHERE rowid=x.a AND rowid=2) FROM u x ORDER BY x.a", "2|20\n4|\n"),
])
def test_aggregate_and_constant_ordering(run_cli, query, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP_where__whereLoopAddOr_and11+query+";")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


def test_without_rowid_primary_key_payload_null_sort(run_cli):
    r = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE w(a INTEGER PRIMARY KEY,b INTEGER) WITHOUT ROWID;
INSERT INTO w VALUES(1,20),(2,10),(3,NULL);
SELECT a,b FROM w WHERE a=1 ORDER BY b NULLS LAST;
SELECT a,b FROM w WHERE a IN (1,2) ORDER BY a,b NULLS LAST;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "1|20\n1|20\n2|10\n")


def test_virtual_delete_uses_multiple_row_path(run_cli):
    r = run_cli("-batch", ":memory:", stdin="""
CREATE VIRTUAL TABLE f USING fts4(content);
INSERT INTO f VALUES('first'),('second'),('third');
DELETE FROM f WHERE rowid>1;
SELECT content FROM f;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "first\n")


def test_single_row_update_covering_index_with_trigger(run_cli):
    r = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a INTEGER UNIQUE,b);
INSERT INTO t VALUES(1,'old');
CREATE TABLE log(x);
CREATE TRIGGER audit AFTER UPDATE ON t BEGIN INSERT INTO log VALUES(new.b); END;
UPDATE t SET b='new' WHERE a=1;
SELECT x FROM log;
""")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "new\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM t WHERE rowid=a ORDER BY a", "1\n2\n3\n"),
    ("SELECT a FROM t INDEXED BY ta WHERE a=2 ORDER BY rowid NULLS LAST", "2\n"),
    ("DELETE FROM t WHERE a=(SELECT 2); SELECT group_concat(a) FROM t", "1,3\n"),
    ("CREATE INDEX constant_partial ON t(a) WHERE 2=2; SELECT a FROM t WHERE 2=2 ORDER BY a", "1\n2\n3\n"),
    ("CREATE INDEX null_partial ON t(a) WHERE b>NULL; SELECT a FROM t WHERE b IS NOT NULL ORDER BY a", "1\n2\n3\n"),
])
def test_remaining_simple_conditions(run_cli, query, expected):
    r = run_cli("-batch", ":memory:", stdin=SETUP_where__whereLoopAddOr_and11+query+";")
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", expected)


def test_planner_search_limit_in_or_subplans(run_cli):
    # Multiple valid equality candidates on each key create many possible
    # access paths while agreeing on the data and the final answer.
    columns = [f'c{i}' for i in range(7)]
    fields = ','.join(columns)
    equalities = ' AND '.join(f'{c}={v}' for c in columns for v in
                             ('1', 'abs(1)', 'coalesce(1,0)', '(1+0)', 'length(\'x\')'))
    r = run_cli('-batch', ':memory:', stdin=f"""
CREATE TABLE t({fields});
CREATE INDEX ti ON t({fields});
INSERT INTO t VALUES(1,1,1,1,1,1,1);
SELECT count(*) FROM t WHERE (({equalities}) OR c0=9) AND c6>0;
""", timeout=60)
    assert (r.exit_code, r.stderr, r.stdout) == (0, '', '1\n')


def test_wide_skip_scan_heap_boundaries(run_cli, query_policy):
    setup = """
CREATE TABLE w(a,b,c,d,e,f);
INSERT INTO w VALUES(1,1,1,1,1,9),(2,2,2,2,2,9);
CREATE INDEX wi ON w(a,b,c,d,e,f);
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000 100000000 10000000 1000000 100000 10000 1';
ANALYZE sqlite_schema;
"""
    for budget in list(range(0,24577,8))+[1048576]:
        r = run_cli('-batch', '-lookaside', '0', '0', ':memory:', stdin=
                    f'.bail on\n.load {query_policy}\n'+setup+
                    f'SELECT arm_policy(21,1,{budget});\nSELECT sum(f) FROM w WHERE f=9;\n')
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ('', f'{budget}\n18\n'), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f'{budget}\n'), budget
            assert 'out of memory' in r.stderr, (budget, r.stderr)


@pytest.mark.parametrize('aggregate,expected', [('min', '1\n'), ('max', '3\n')])
def test_minmax_aggregate_column_over_ordered_subquery(run_cli, aggregate, expected):
    r = run_cli('-batch', ':memory:', stdin=SETUP_where__whereLoopAddOr_and11+
                f'SELECT {aggregate}(a) FROM (SELECT a FROM t ORDER BY a LIMIT 3);')
    assert (r.exit_code, r.stderr, r.stdout) == (0, '', expected)


@pytest.mark.parametrize('right_join', [False, True])
def test_wide_expression_index_heap_boundaries(run_cli, query_policy, right_join):
    expressions = ','.join(f'a+{i}' for i in range(96))
    setup = f"""
CREATE TABLE w(a,b);
INSERT INTO w VALUES(1,'one'),(2,'two'),(3,'three');
CREATE INDEX wi ON w(a,{expressions});
CREATE TABLE l(a); INSERT INTO l VALUES(2);
"""
    query = ('SELECT sum(w.a+0) FROM l RIGHT JOIN w INDEXED BY wi ON l.a=w.a'
             if right_join else 'SELECT sum(a+0) FROM w INDEXED BY wi')
    for budget in list(range(0,65537,32))+[1048576]:
        r = run_cli('-batch', '-lookaside', '0', '0', ':memory:', stdin=
                    f'.bail on\n.load {query_policy}\n'+setup+
                    f'SELECT arm_policy(21,1,{budget});\n{query};\n')
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ('', f'{budget}\n6\n'), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f'{budget}\n'), budget
            assert 'out of memory' in r.stderr, (budget, r.stderr)


def test_many_right_join_allocation_boundaries(run_cli, query_policy):
    joins = 't AS t0' + ''.join(f' RIGHT JOIN t AS t{i} ON t{i-1}.a=t{i}.a' for i in range(1,12))
    setup = 'CREATE TABLE t(a); INSERT INTO t VALUES(1),(2);\n'
    query = f'SELECT sum(t11.a) FROM {joins}'
    for budget in list(range(0,65537,32))+[1048576]:
        r = run_cli('-batch', '-lookaside', '0', '0', ':memory:', stdin=
                    f'.bail on\n.load {query_policy}\n'+setup+
                    f'SELECT arm_policy(21,1,{budget});\n{query};\n')
        if r.exit_code == 0:
            assert (r.stderr, r.stdout) == ('', f'{budget}\n3\n'), budget
        else:
            assert (r.exit_code, r.stdout) == (1, f'{budget}\n'), budget
            assert 'out of memory' in r.stderr, (budget, r.stderr)


@pytest.mark.parametrize('query,expected', [
    ('SELECT count(DISTINCT a) FROM (SELECT a FROM t ORDER BY a LIMIT 3)', '3\n'),
    ('SELECT b,count(DISTINCT a) FROM (SELECT a,b FROM t ORDER BY b,a LIMIT 3) GROUP BY b', '10|1\n20|1\n30|1\n'),
    ('SELECT count(DISTINCT a) FROM (SELECT a FROM t ORDER BY a LIMIT 3) ORDER BY a', '3\n'),
])
def test_distinct_aggregate_ordered_subquery(run_cli, query, expected):
    r = run_cli('-batch', ':memory:', stdin=SETUP_where__whereLoopAddOr_and11+query+';')
    assert (r.exit_code, r.stderr, r.stdout) == (0, '', expected)

# ---- targeted: wherecode__sqlite3WhereCodeOneLoopStart_and4 ----
# WHERE code generation exercised through the SQLite shell.
SETUP_wherecode__sqlite3WhereCodeOneLoopStart_and4 = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a);
"""


@pytest.mark.parametrize("query,expected", [
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON t.a=u.a ORDER BY u.a",
     "2|2\nNULL|4\n"),
    ("SELECT t.a,u.a FROM t RIGHT JOIN u ON 1 ORDER BY t.a,u.a",
     "1|2\n1|4\n2|2\n2|4\n3|2\n3|4\n"),
    ("SELECT t.c FROM t CROSS JOIN u WHERE t.a=1 OR t.b=20 ORDER BY t.a,u.a",
     "x\nx\ny\ny\n"),
    ("SELECT min(a),max(b) FROM t", "1|30\n"),
    ("SELECT min(a) FROM t", "1\n"),
    ("SELECT count(*) FROM t LEFT JOIN (SELECT a FROM u LIMIT 2) q ON q.a=t.a",
     "3\n"),
    ("SELECT q.a,u.a FROM (SELECT a FROM t LIMIT 3) q RIGHT JOIN u ON q.a=u.a ORDER BY u.a",
     "2|2\nNULL|4\n"),
])
def test_join_and_explain_results(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:",
                     stdin=SETUP_wherecode__sqlite3WhereCodeOneLoopStart_and4 + ".eqp on\n" + query + ";\n")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert "QUERY PLAN" in result.stdout
    assert result.stdout.endswith(expected)


@pytest.mark.parametrize("predicate,expected", [("c>=2", "2\n3\n"), ("c<=2", "1\n2\n")])
def test_in_seekscan_range(run_cli, predicate, expected):
    members = ",".join(map(str, range(1, 26)))
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE s(a,b,c NOT NULL);
INSERT INTO s VALUES(1,1,1),(1,2,2),(1,3,3);
CREATE INDEX si ON s(a,b,c); ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000 10 1 1'; ANALYZE sqlite_schema;
SELECT b FROM s INDEXED BY si WHERE a=1 AND b IN ({members}) AND {predicate} ORDER BY b;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_or_index_reads_inside_trigger(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP_wherecode__sqlite3WhereCodeOneLoopStart_and4 + """
CREATE TABLE log(value);
CREATE TRIGGER capture AFTER INSERT ON u BEGIN
  INSERT INTO log SELECT c FROM t WHERE a=new.a OR b=new.b;
END;
INSERT INTO u VALUES(1,30,'trigger');
SELECT value FROM log ORDER BY value;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "x\nz\n")


@pytest.mark.parametrize("query,expected", [
    ("SELECT t.a,u.a FROM t INDEXED BY ta CROSS JOIN u INDEXED BY ua "
     "WHERE (t.a,u.a) IN (SELECT a,b/10 FROM t) ORDER BY 1,2", "2|2\n"),
    ("SELECT t.a,u.a FROM t INDEXED BY ta CROSS JOIN u INDEXED BY ua "
     "WHERE (t.a,u.a) IN (VALUES(1,2),(2,4)) ORDER BY 1,2", "1|2\n2|4\n"),
    ("SELECT t.a,u.a FROM t LEFT JOIN u ON t.a=u.a AND u.b BETWEEN 10 AND 30 "
     "ORDER BY t.a", "1|\n2|2\n3|\n"),
    ("SELECT t.a FROM t INDEXED BY ta CROSS JOIN u "
     "WHERE t.a BETWEEN 1 AND u.a ORDER BY t.a,u.a", "1\n1\n2\n2\n3\n"),
])
def test_partial_constraint_dependencies(run_cli, query, expected):
    result = run_cli("-batch", ":memory:", stdin=SETUP_wherecode__sqlite3WhereCodeOneLoopStart_and4 + query + ";\n")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_nested_right_join_limit(run_cli):
    def joins(prefix):
        return f"t AS {prefix}0" + "".join(
            f" RIGHT JOIN t AS {prefix}{i} ON 1" for i in range(1, 55)
        )
    result = run_cli("-batch", ":memory:", stdin=
                     "CREATE TABLE t(a);\nSELECT (SELECT count(*) FROM "
                     + joins("i") + ") FROM " + joins("o") + ";\n", timeout=60)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "too many RIGHT JOINs" in result.stderr


def test_explain_join_under_heap_limits(run_cli, query_policy):
    # Multiple scans grow the VDBE while constructing EXPLAIN text. A heap
    # limit can exhaust that allocation before the next explanation is added.
    sources = "t" + "".join(f" CROSS JOIN singleton AS s{i}" for i in range(8))
    query = (f"EXPLAIN QUERY PLAN SELECT sum(length(t.c)) FROM {sources} "
             "WHERE t.a=1 OR t.b=20")
    setup = SETUP_wherecode__sqlite3WhereCodeOneLoopStart_and4 + "CREATE TABLE singleton(k); INSERT INTO singleton VALUES(1);\n"
    saw_oom = saw_plan = False
    for budget in list(range(0, 131073, 64)) + [1048576]:
        result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                         f".bail on\n.load {query_policy}\n" + setup
                         + f"SELECT arm_policy(21,1,{budget});\n{query};\n")
        if result.exit_code == 0:
            saw_plan = True
            assert result.stderr == "", budget
            assert result.stdout.startswith(f"{budget}\nQUERY PLAN\n"), budget
            assert "MULTI-INDEX OR" in result.stdout, budget
            assert "SCAN s7" in result.stdout, budget
        else:
            saw_oom = True
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, (budget, result.stderr)
    assert saw_oom and saw_plan

# ---- targeted: whereexpr__whereAddLimitExpr_and5 ----
# Planner regressions exercised through the sqlite3 command-line shell.
@pytest.mark.parametrize("comparison", [
    "(SELECT 2,20) = (a,b)",
    "(SELECT 2,20) IS (a,b)",
    "(SELECT 2,20) = (SELECT a,b)",
])
def test_row_comparison_with_subquery(run_cli, comparison):
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t(a,b);
INSERT INTO t VALUES(1,10),(2,20),(2,21);
SELECT a,b FROM t WHERE {comparison};
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2|20\n")


def test_or_preserves_collation_after_commuting(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a TEXT COLLATE NOCASE,b TEXT COLLATE BINARY);
INSERT INTO t VALUES('a','A'),('a','b'),('c','b'),('x','x');
SELECT rowid FROM t WHERE a<b OR b=a ORDER BY rowid;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n4\n")


def test_or_join_preserves_operand_collation(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE x(a TEXT COLLATE NOCASE);
CREATE TABLE y(b TEXT COLLATE BINARY);
INSERT INTO x VALUES('a');
INSERT INTO y VALUES('A'),('b'),('a');
SELECT y.rowid FROM x,y
WHERE (x.a<y.b AND x.rowid=1) OR (y.b=x.a AND x.rowid=1)
ORDER BY y.rowid;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "2\n3\n")


def test_ordinary_columns_in_auxiliary_operators(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a TEXT,b TEXT);
INSERT INTO t VALUES('alpha','a'),('beta','z'),(NULL,'n');
SELECT rowid FROM t WHERE instr(a,b) ORDER BY rowid;
SELECT rowid FROM t WHERE 'alpha' != a ORDER BY rowid;
SELECT rowid FROM t WHERE 'alpha' IS NOT a ORDER BY rowid;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1\n2\n2\n3\n",
    )


def test_like_wildcard_followed_by_suffix(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a TEXT);
CREATE INDEX ti ON t(a COLLATE NOCASE);
INSERT INTO t VALUES('alphabet'),('albatross'),('ALNET'),('beta'),('al');
SELECT a FROM t WHERE a LIKE 'al%t' ORDER BY a;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "ALNET\nalphabet\n",
    )


@pytest.mark.parametrize("predicate,expected", [
    ("('x'||value) LIKE 'x1%'", "1\n"),
    ("value=1 OR value=+start", "1\n"),
    ("value=start OR value>start", "1\n2\n3\n"),
    ("value IS NOT NULL", "1\n2\n3\n"),
])
def test_virtual_table_limit_with_derived_terms_whereexpr__whereAddLimitExpr_and5(run_cli, predicate, expected):
    result = run_cli("-batch", ":memory:", stdin=f"""
SELECT value FROM generate_series(1,5) WHERE {predicate} LIMIT 3;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("query,expected", [
    ("SELECT value FROM generate_series(1,5) LIMIT 2 OFFSET 1", "2\n3\n"),
    ("SELECT value FROM generate_series(1,5) LIMIT 1+1 OFFSET 1+0", "2\n3\n"),
    ("SELECT t.a,g.value FROM t LEFT JOIN generate_series(1,3) g ON g.value!=t.a ORDER BY t.a,g.value", "1|2\n1|3\n4|1\n4|2\n4|3\n"),
])
def test_planning_with_user_heap_limit(run_cli, query_policy, query, expected):
    for budget in list(range(0,16385,8)) + [1048576]:
        result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
            f".bail on\n.load {query_policy}\n"
            "CREATE TABLE t(a); INSERT INTO t VALUES(1),(4);\n"
            "SELECT value FROM generate_series(1,0);\n"
            f"SELECT arm_policy(21,1,{budget});\n{query};\n")
        if result.exit_code == 0:
            assert (result.stderr, result.stdout) == ("", f"{budget}\n" + expected), budget
        else:
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, budget

# ---- targeted: where__whereRightSubexprIsColumn_and5 ----
# CLI regressions for expression, equivalence, and join planning.
def test_indexed_expression_equivalence(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a, label);
CREATE TABLE u(b, label);
CREATE INDEX tx ON t(a+0);
CREATE INDEX ux ON u(b+0);
INSERT INTO t VALUES(1,'one'),(2,'two'),(3,'three');
INSERT INTO u VALUES(2,'match'),(4,'other');
SELECT t.label,u.label FROM t CROSS JOIN u
WHERE t.a+0=u.b+0 ORDER BY t.label;
""")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "two|match\n", "")


def test_equivalence_class_exceeds_scanner_capacity(run_cli):
    columns = [f"c{i}" for i in range(14)]
    equalities = " AND ".join(f"c0={name}" for name in columns[1:])
    result = run_cli("-batch", ":memory:", stdin=f"""
CREATE TABLE t({','.join(columns)});
CREATE INDEX ti ON t(c0);
INSERT INTO t VALUES({','.join(['7']*14)}),({','.join(['8']*13+['9'])});
SELECT c0 FROM t WHERE {equalities};
""")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "7\n", "")


def test_partial_unique_index_does_not_remove_distinct(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a NOT NULL,active);
CREATE UNIQUE INDEX partial_unique ON t(a) WHERE active=1;
INSERT INTO t VALUES(1,1),(1,0),(2,0),(2,0);
SELECT DISTINCT a FROM t;
""")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "1\n2\n", "")


def test_bloom_filter_before_left_join_preserves_missing_rows(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE l(k); INSERT INTO l VALUES(1),(2),(3),(999);
CREATE TABLE u(k INTEGER,v INTEGER); INSERT INTO u VALUES(1,10),(2,20),(3,30);
CREATE TABLE r(k INTEGER,v INTEGER); INSERT INTO r VALUES(1,100),(3,300);
CREATE INDEX uk ON u(k); CREATE INDEX rk ON r(k);
ANALYZE;
UPDATE sqlite_stat1 SET stat='1000000000' WHERE tbl='l';
UPDATE sqlite_stat1 SET stat='100 1' WHERE tbl IN ('u','r');
ANALYZE sqlite_schema;
.eqp on
SELECT l.k,u.v,coalesce(r.v,-1)
FROM l CROSS JOIN u INDEXED BY uk LEFT JOIN r INDEXED BY rk ON r.k=l.k
WHERE u.k=l.k AND u.v>0 ORDER BY l.k;
""")
    assert result.exit_code == 0
    assert result.stderr == ""
    assert "BLOOM FILTER ON u (k=?)" in result.stdout
    assert result.stdout.endswith("1|10|100\n2|20|-1\n3|30|300\n")


def test_automatic_index_under_heap_limit(run_cli, query_policy):
    columns = [f"c{i}" for i in range(8)]
    definitions = ",".join(f"{name} INTEGER" for name in columns)
    values = ",".join(str(i) for i in range(8))
    # Single-table terms also make the automatic index partial. Copying
    # these constraints during construction consumes the query's heap budget.
    predicates = " AND ".join(
        [f"u.c7>={i}" for i in range(-12, 8)] +
        [f"t.{name}=u.{name}" for name in columns]
    )
    setup = f"""
CREATE TABLE t({definitions});
CREATE TABLE u({definitions});
INSERT INTO t VALUES({values});
INSERT INTO u VALUES({values}),({values});
"""
    for budget in list(range(0,32769,8)) + [1048576]:
        result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
            f".bail on\n.load {query_policy}\n" + setup +
            f"SELECT arm_policy(21,1,{budget});\n" +
            f"SELECT count(*) FROM t CROSS JOIN u WHERE {predicates};\n")
        if result.exit_code == 0:
            assert (result.stdout, result.stderr) == (f"{budget}\n2\n", ""), budget
        else:
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, budget

# ---- targeted: window__sqlite3WindowCodeInit_and1 ----
# Exercise window frame caching and bounded-minimum preparation via the CLI.
SETUP_window__sqlite3WindowCodeInit_and1 = """
CREATE TABLE t(id INTEGER PRIMARY KEY, value INTEGER);
INSERT INTO t VALUES(1,30),(2,10),(3,20),(4,5);
"""


def test_first_value_caches_an_unbounded_frame(run_cli):
    result = run_cli("-batch", ":memory:", stdin=SETUP_window__sqlite3WindowCodeInit_and1 + """
SELECT id, first_value(value) OVER (
  ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
) FROM t ORDER BY id;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (
        0, "", "1|30\n2|30\n3|30\n4|30\n"
    )


@pytest.mark.parametrize("count", [16, 64])
def test_bounded_minimum_preparation_with_heap_limit(run_cli, query_policy, count):
    # Distinct arguments keep the compiler from merging the window functions.
    windows = ",".join(f"min(value+{i}) OVER w AS v{i}" for i in range(count))
    total = "+".join(f"v{i}" for i in range(count))
    query = (
        f"SELECT sum({total}) FROM (SELECT {windows} FROM t "
        "WINDOW w AS (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW));"
    )
    expected = 55 * count + 2 * count * (count - 1)
    for budget in range(0, 131073, 64):
        result = run_cli(
            "-batch", "-lookaside", "0", "0", ":memory:",
            stdin=f".bail on\n.load {query_policy}\n" + SETUP_window__sqlite3WindowCodeInit_and1
            + f"SELECT arm_policy(21,1,{budget});\n" + query,
        )
        if result.exit_code == 0:
            assert (result.stderr, result.stdout) == (
                "", f"{budget}\n{expected}\n"
            ), budget
        else:
            assert (result.exit_code, result.stdout) == (1, f"{budget}\n"), budget
            assert "out of memory" in result.stderr, (budget, result.stderr)
