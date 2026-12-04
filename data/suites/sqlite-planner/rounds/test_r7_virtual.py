"""Loadable virtual-table planner errors and late resource limits."""
from pathlib import Path
import subprocess

import pytest

from test_r2_vtab import SOURCE


@pytest.fixture(scope="module")
def late_probe(tmp_path_factory):
    directory = tmp_path_factory.mktemp("r7_probe")
    repo = Path(__file__).resolve().parents[4]
    source = SOURCE.replace("typedef struct { sqlite3_vtab base;", """
static sqlite3_int64 bestBudget=-1;
static void budget(sqlite3_context *ctx,int n,sqlite3_value **v){
  bestBudget=sqlite3_value_int64(v[0]);
  sqlite3_result_int64(ctx,bestBudget);
}
typedef struct { sqlite3_vtab base;""")
    source = source.replace("if(mode==106)return SQLITE_NOMEM;", """
  if((mode==108 || mode==109) && p->nConstraint){
    /* Broken modules must be rejected before the invalid offset is used. */
    struct sqlite3_index_constraint *c=(struct sqlite3_index_constraint*)p->aConstraint;
    c[0].iTermOffset=mode==108 ? -1 : 2147483647;
    p->aConstraintUsage[0].argvIndex=1;
    return SQLITE_OK;
  }
  if(mode==106)return SQLITE_NOMEM;""")
    source = source.replace("p->idxNum=31;", """
  p->idxNum=31;
  if(bestBudget>=0){
    sqlite3_hard_heap_limit64(sqlite3_memory_used()+bestBudget);
    bestBudget=-1;
  }""")
    source = source.replace('sqlite3_overload_function(db,"probe_equal",2);', """
  sqlite3_create_function(db,"best_budget",1,SQLITE_UTF8,0,budget,0,0);
  sqlite3_overload_function(db,"probe_equal",2);""")
    path = directory / "lateprobe.c"
    path.write_text("#include <stdio.h>\n"+source)
    library = directory / "lateprobe.so"
    built = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo/"src"), str(path), "-o", str(library)],
        capture_output=True, text=True, timeout=30,
    )
    assert built.returncode == 0, built.stderr
    return library


@pytest.mark.parametrize("mode", [108,109])
def test_shell_rejects_invalid_virtual_constraint_offsets(run_cli, late_probe, mode):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {late_probe} sqlite3_branchprobe_init
CREATE VIRTUAL TABLE v USING branchprobe({mode});
SELECT a FROM v WHERE a=2;
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "", "Parse error near line 4: v.xBestIndex malfunction\n",
    )


@pytest.mark.parametrize("mode", [0,1,4,5])
@pytest.mark.parametrize("query,expected", [
    ("SELECT sum(a) FROM v WHERE (a,b) IN (VALUES(2,20),(4,40))", "6\n"),
    ("SELECT sum(a) FROM (SELECT a FROM v WHERE a IN (2,4) LIMIT 1 OFFSET 1)", "4\n"),
    ("SELECT sum(a) FROM v WHERE a IN (SELECT x FROM rhs)", "6\n"),
    ("SELECT sum(a) FROM v WHERE a IN (2,4) AND b IN (20,40)", "6\n"),
])
@pytest.mark.parametrize("budget", list(range(0,8193,32))+[1048576])
def test_virtual_loop_codegen_with_heap_limit_in_best_index(run_cli, late_probe, mode, query, expected, budget):
    result = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=f"""
.bail on
.load {late_probe} sqlite3_branchprobe_init
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE rhs(x INTEGER PRIMARY KEY); INSERT INTO rhs VALUES(2),(4);
SELECT best_budget({budget});
{query};
""")
    if result.exit_code == 0:
        assert (result.stderr, result.stdout) == ("", f"{budget}\n"+expected)
    else:
        assert result.exit_code == 1
        assert result.stdout == f"{budget}\n"
        assert "out of memory" in result.stderr
