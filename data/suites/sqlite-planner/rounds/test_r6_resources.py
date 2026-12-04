"""User-installed authorization and per-query resource limits in the shell."""
from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def query_policy(tmp_path_factory):
    directory = tmp_path_factory.mktemp("r6_policy")
    source = directory / "querypolicy.c"
    source.write_text(r'''
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
typedef struct Policy {
  int event;
  int remaining;
  sqlite3_int64 budget;
} Policy;
static int authorize(void *context,int event,const char *a,const char *b,
                     const char *schema,const char *trigger){
  Policy *p = (Policy*)context;
  if(event==p->event && p->remaining>0 && --p->remaining==0){
    if(p->budget<0) return SQLITE_DENY;
    sqlite3_hard_heap_limit64(sqlite3_memory_used()+p->budget);
  }
  return SQLITE_OK;
}
static void arm(sqlite3_context *ctx,int argc,sqlite3_value **argv){
  Policy *p = (Policy*)sqlite3_user_data(ctx);
  p->event = sqlite3_value_int(argv[0]);
  p->remaining = sqlite3_value_int(argv[1]);
  p->budget = sqlite3_value_int64(argv[2]);
  sqlite3_result_int64(ctx,p->budget);
}
int sqlite3_querypolicy_init(sqlite3 *db,char **err,const sqlite3_api_routines *api){
  Policy *p;
  int rc;
  SQLITE_EXTENSION_INIT2(api);
  p = sqlite3_malloc(sizeof(*p));
  if(!p) return SQLITE_NOMEM;
  p->event = p->remaining = 0;
  p->budget = 0;
  rc = sqlite3_create_function_v2(db,"arm_policy",3,SQLITE_UTF8,p,arm,0,0,sqlite3_free);
  if(rc==SQLITE_OK) rc = sqlite3_set_authorizer(db,authorize,p);
  return rc;
}
''')
    library = directory / "querypolicy.so"
    repo = Path(__file__).resolve().parents[4]
    built = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo / "src"),
         str(source), "-o", str(library)],
        capture_output=True, text=True, timeout=30,
    )
    assert built.returncode == 0, built.stderr
    return library


SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT);
INSERT INTO t VALUES(1,10,'x'),(2,20,'y'),(3,30,'z');
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b);
CREATE TABLE u(a INTEGER,b INTEGER,c TEXT);
INSERT INTO u VALUES(2,20,'y'),(4,40,'w');
CREATE INDEX ua ON u(a,b);
"""


CASES = [
    ("SELECT count(*) ,sum(x) FROM (SELECT row_number() OVER () x FROM t)", "3|6\n"),
    ("SELECT count(*),sum(x) FROM (SELECT sum(b) OVER (ORDER BY a ROWS 1 PRECEDING) x FROM t)", "3|90\n"),
    ("SELECT count(*),sum(x) FROM (SELECT row_number() OVER (ORDER BY a) x,sum(b) OVER () y FROM t)", "3|6\n"),
    ("SELECT count(DISTINCT a) FROM t", "3\n"),
    ("SELECT count(*),sum(a) FROM (SELECT DISTINCT a FROM t ORDER BY a)", "3|6\n"),
    ("SELECT count(*),sum(a) FROM (SELECT a FROM t UNION SELECT a FROM u ORDER BY a COLLATE NOCASE)", "4|10\n"),
    ("SELECT count(*),sum(a) FROM (SELECT a FROM t UNION SELECT a FROM u UNION SELECT a+10 FROM t ORDER BY a)", "7|46\n"),
    ("SELECT sum(t.a) FROM t CROSS JOIN u WHERE t.a=u.a AND t.b=u.b", "2\n"),
    ("SELECT count(*),sum(a) FROM (WITH q AS MATERIALIZED (SELECT a FROM t) SELECT x.a FROM q x,q y WHERE x.a=y.a)", "3|6\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("ordinal", [1,2])
@pytest.mark.parametrize("budget", range(0,16385,32))
def test_query_compilation_and_execution_with_authorized_heap_limit(
    run_cli, query_policy, query, expected, ordinal, budget,
):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=
                     f".bail on\n.load {query_policy}\n"+SETUP+
                     f"SELECT arm_policy(21,{ordinal},{budget});\n{query};\n")
    # Each SELECT has a specified successful result. If the user-imposed
    # resource limit is exhausted, SQLite must fail before emitting that
    # single aggregate row and the shell must report SQLITE_NOMEM.
    if result.exit_code == 0:
        assert result.stderr == ""
        assert result.stdout == f"{budget}\n"+expected
    else:
        assert result.exit_code == 1
        assert result.stdout == f"{budget}\n"
        assert "out of memory" in result.stderr


@pytest.mark.parametrize("event,query", [
    (21, "SELECT a FROM t"),
    (33, "WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<3) SELECT x FROM q"),
])
def test_shell_reports_denied_select_or_recursive_authorization(run_cli, query_policy, event, query):
    result = run_cli("-batch", ":memory:", stdin=
                     f".bail on\n.load {query_policy}\n"+SETUP+
                     f"SELECT arm_policy({event},1,-1);\n{query};\n")
    assert result.exit_code == 1
    assert result.stdout == "-1\n"
    assert "not authorized" in result.stderr
