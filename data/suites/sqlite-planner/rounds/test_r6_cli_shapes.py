from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize("query,expected", [
    ("SELECT value FROM json_each('[0,1,2]') WHERE ifnull(value,0) ORDER BY value", "1\n2\n"),
    ("SELECT value FROM generate_series(1,5) WHERE value!=start ORDER BY value", "2\n3\n4\n5\n"),
    ("SELECT value FROM generate_series(1,5) WHERE value IS NOT start ORDER BY value", "2\n3\n4\n5\n"),
    ("SELECT value FROM generate_series(1,3) WHERE sqlite_version() ORDER BY value", "1\n2\n3\n"),
    ("SELECT x.value,t.a FROM generate_series() x LEFT JOIN t ON t.a=x.value WHERE x.start=1 AND x.stop=3 ORDER BY x.value", "1|NULL\n2|2\n3|NULL\n"),
    ("SELECT t.a,x.value FROM t LEFT JOIN generate_series() x ON x.start=1 AND x.stop=3 AND x.value=t.a ORDER BY t.a", "2|2\n"),
    ("SELECT x.value,y.value FROM json_each('[1,2]') x JOIN json_each('[2,3]') y WHERE x.value!=y.value ORDER BY x.value,y.value", "1|2\n1|3\n2|3\n"),
])
def test_virtual_functions_without_arguments_and_same_table_comparisons(run_cli, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=
                     "CREATE TABLE t(a); INSERT INTO t VALUES(2);"+query+";")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


def test_full_and_short_column_names_with_star_expansion(run_cli):
    result = run_cli("-batch", ":memory:", stdin="""
CREATE TABLE t(a,b); INSERT INTO t VALUES(1,2);
PRAGMA full_column_names=ON; PRAGMA short_column_names=ON;
.headers on
SELECT t.*,t.a+0 AS computed FROM t;
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "a|b|computed\n1|2|1\n")


def test_without_rowid_payload_cannot_drive_big_null_sort(run_cli):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin="""
CREATE TABLE t(a INTEGER PRIMARY KEY,b INTEGER) WITHOUT ROWID;
INSERT INTO t VALUES(1,20),(2,NULL),(3,10);
SELECT min(b) FROM t WHERE a IN (1,2);
SELECT a,b FROM t WHERE a IN (1,2) ORDER BY b NULLS LAST LIMIT 1;
SELECT min(b) FROM t WHERE a IN (1,2,3);
""")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", "20\n1|20\n10\n")


def test_index_with_missing_collation_is_deactivated_and_query_replanned(run_cli, tmp_path):
    source = tmp_path / "collation.c"
    source.write_text(r'''
#include <string.h>
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
static int compare(void *ctx,int na,const void *a,int nb,const void *b){
  int n = na<nb ? na : nb;
  int rc = memcmp(a,b,n);
  return rc ? rc : na-nb;
}
int sqlite3_collation_init(sqlite3 *db,char **err,const sqlite3_api_routines *api){
  SQLITE_EXTENSION_INIT2(api);
  return sqlite3_create_collation(db,"r6coll",SQLITE_UTF8,0,compare);
}
''')
    library = tmp_path / "collation.so"
    repo = Path(__file__).resolve().parents[4]
    built = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo / "src"),
         str(source), "-o", str(library)],
        capture_output=True, text=True, timeout=30,
    )
    assert built.returncode == 0, built.stderr
    database = tmp_path / "collation.db"
    created = run_cli("-batch", str(database), stdin=f"""
.load {library}
CREATE TABLE t(a TEXT,payload TEXT);
INSERT INTO t VALUES('b',hex(zeroblob(100))),('a',hex(zeroblob(100))),('c',hex(zeroblob(100)));
CREATE INDEX ti ON t(a COLLATE r6coll);
SELECT group_concat(a,',' ORDER BY rowid) FROM t;
""")
    assert (created.exit_code, created.stderr, created.stdout) == (0, "", "b,a,c\n")
    reopened = run_cli("-batch", str(database), stdin="""
SELECT group_concat(a,',' ORDER BY rowid) FROM t;
SELECT a FROM t ORDER BY rowid;
""")
    assert (reopened.exit_code, reopened.stderr, reopened.stdout) == (0, "", "b,a,c\nb\na\nc\n")
