"""Exercise user-configured heap limits while compiling complex SQL."""
from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def heap_extension(tmp_path_factory):
    directory = tmp_path_factory.mktemp("heapbudget")
    source = directory / "heapbudget.c"
    source.write_text(r'''
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
static void budget(sqlite3_context *ctx,int argc,sqlite3_value **argv){
  sqlite3_int64 n=sqlite3_value_int64(argv[0]);
  sqlite3_hard_heap_limit64(sqlite3_memory_used()+n);
  sqlite3_result_int64(ctx,n);
}
int sqlite3_heapbudget_init(sqlite3 *db,char **err,const sqlite3_api_routines *api){
  SQLITE_EXTENSION_INIT2(api);
  return sqlite3_create_function(db,"heap_budget",1,SQLITE_UTF8,0,budget,0,0);
}
''')
    library = directory / "heapbudget.so"
    repo = Path(__file__).resolve().parents[4]
    built = subprocess.run(["cc","-shared","-fPIC","-I",str(repo),"-I",str(repo / "src"),str(source),"-o",str(library)],capture_output=True,text=True,timeout=30)
    assert built.returncode == 0, built.stderr
    return library


SETUP = """
CREATE TABLE t(a INTEGER,b INTEGER,c TEXT,d INTEGER);
INSERT INTO t VALUES(1,10,'x',1),(2,20,'y',2),(3,30,'z',3);
CREATE INDEX ta ON t(a); CREATE INDEX tb ON t(b); CREATE INDEX tc ON t(c);
CREATE INDEX td ON t(d); CREATE INDEX tab ON t(a,b); CREATE INDEX tba ON t(b,a);
CREATE INDEX tx ON t(a+b); CREATE INDEX ty ON t(length(c));
CREATE TABLE result(x);
CREATE VIEW v AS SELECT a,b,c,d FROM t UNION ALL SELECT a,b,c,d FROM t UNION ALL SELECT a,b,c,d FROM t;
"""


QUERIES = [
    "INSERT INTO result SELECT sum(a) FROM t WHERE (a=1 OR b=20 OR d=3) AND c IN ('x','y','z')",
    "INSERT INTO result SELECT sum(x.a) FROM t x,t y,t z WHERE x.a=y.a AND y.b=z.b AND (x.a=1 OR x.b=20 OR x.d=3)",
    "INSERT INTO result SELECT sum(a) FROM (SELECT a,b FROM v UNION ALL SELECT a,b FROM v UNION ALL SELECT a,b FROM v) WHERE a BETWEEN 1 AND 3",
    "INSERT INTO result SELECT sum(b) OVER (PARTITION BY d ORDER BY a ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM v ORDER BY a",
    "INSERT INTO result SELECT nth_value(b,2) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING EXCLUDE TIES) FROM v ORDER BY a",
    "INSERT INTO result SELECT sum(b) FROM v GROUP BY a HAVING count(DISTINCT c)>0 ORDER BY a DESC",
    "INSERT INTO result WITH q AS MATERIALIZED (SELECT * FROM v ORDER BY a) SELECT x.a FROM q x,q y,q z WHERE x.a=y.a AND y.b=z.b",
    "INSERT INTO result SELECT a FROM t UNION SELECT a FROM t INTERSECT SELECT a FROM t EXCEPT SELECT a FROM t ORDER BY a",
    "CREATE TABLE saved AS SELECT * FROM (t LEFT JOIN (SELECT a,b FROM v) q USING(a)) FULL JOIN t u USING(a)",
    "INSERT INTO result WITH RECURSIVE q(a) AS (SELECT a FROM t UNION SELECT a+1 FROM q WHERE a<5 ORDER BY 1 DESC) SELECT a FROM q",
    "INSERT INTO result SELECT min(b) FROM t WHERE a IN (1,2,3) AND b>0",
    "INSERT INTO result SELECT count(*) FROM v",
    "INSERT INTO result SELECT sum(x.a) FROM t x LEFT JOIN t y ON x.a=y.a RIGHT JOIN t z ON y.b=z.b WHERE z.d>0",
    "INSERT INTO result SELECT sum(a) FROM t WHERE c LIKE 'x%' OR c GLOB 'y*'",
    "INSERT INTO result SELECT a FROM t WHERE (a,b,d) IN (SELECT a,b,d FROM t ORDER BY d,a) ORDER BY a",
    "INSERT INTO result SELECT a FROM generate_series(1,10) g,t WHERE t.a=g.value AND t.b>0 LIMIT 2 OFFSET 1",
    "INSERT INTO result SELECT sum(DISTINCT b ORDER BY b DESC) FROM t GROUP BY a ORDER BY a",
    "INSERT INTO result SELECT json_group_array(c ORDER BY b DESC) FROM t GROUP BY a ORDER BY a",
    "CREATE TABLE saved AS SELECT sum(b) FILTER(WHERE a>1) OVER () x,sum(b) FILTER(WHERE a>2) OVER () y FROM t ORDER BY sum(b) OVER ()",
    "CREATE TABLE saved AS WITH q AS (SELECT a,b,c,d FROM v) SELECT x.*,y.*,z.* FROM q x,q y,q z WHERE x.a=y.a AND y.a=z.a",
    "INSERT INTO result SELECT row_number() OVER () FROM t",
    "INSERT INTO result SELECT dense_rank() OVER (ORDER BY a) FROM t",
    "INSERT INTO result SELECT rank() OVER (ORDER BY a) FROM t",
    "INSERT INTO result SELECT percent_rank() OVER (ORDER BY a) FROM t",
    "INSERT INTO result SELECT cume_dist() OVER (ORDER BY a) FROM t",
    "INSERT INTO result SELECT ntile(2) OVER (ORDER BY a) FROM t",
    "INSERT INTO result SELECT first_value(b) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING EXCLUDE NO OTHERS) FROM t",
    "INSERT INTO result SELECT last_value(b) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) FROM t",
    "INSERT INTO result SELECT nth_value(b,2) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING EXCLUDE CURRENT ROW) FROM t",
    "INSERT INTO result SELECT lead(b,1,0) OVER (ORDER BY a) FROM t",
    "INSERT INTO result SELECT value FROM generate_series(1,4) WHERE value IN (1,2,3,4) LIMIT 2 OFFSET 1",
    "INSERT INTO result SELECT value FROM generate_series(1,4) WHERE (value,start) IN (VALUES(2,1),(3,1)) LIMIT 2 OFFSET 0",
    "INSERT INTO result SELECT value FROM generate_series(1,4) WHERE value BETWEEN 2 AND 3 ORDER BY value DESC LIMIT 2 OFFSET 0",
    "INSERT INTO result SELECT value FROM json_each('[1,2,3]') WHERE value>1 LIMIT 1 OFFSET 1",
    "INSERT INTO result SELECT t.a FROM generate_series(1,4) g LEFT JOIN t ON g.value=t.a WHERE t.a IS NOT NULL ORDER BY t.a",
    "INSERT INTO result SELECT json_group_array(json_object('a',a)) OVER (ORDER BY a ROWS 1 PRECEDING) FROM t",
]

@pytest.mark.parametrize("query,stats", list(zip(QUERIES, [
    "1|1|6\n", "1|1|6\n", "1|1|54\n", "9|9|420\n", "9|6|60\n",
    "3|3|180\n", "81|81|162\n", "0|0|0\n", "0|0|0\n", "5|5|15\n",
    "1|1|10\n", "1|1|9\n", "1|1|6\n", "1|1|3\n", "3|3|6\n",
    "2|2|5\n", "3|3|60\n", "3|3|0.0\n", "0|0|0\n", "0|0|0\n",
    "3|3|6\n", "3|3|6\n", "3|3|6\n", "3|3|1.5\n", "3|3|2.0\n",
    "3|3|4\n", "3|3|30\n", "3|3|60\n", "3|1|20\n", "3|3|50\n",
    "2|2|5\n", "2|2|5\n", "2|2|5\n", "1|1|3\n", "3|3|6\n", "3|3|0.0\n",
])))
def test_heap_limit_queries_without_resource_pressure(run_cli, query, stats):
    r = run_cli("-batch", ":memory:", stdin=SETUP+query+"; SELECT count(*),count(x),coalesce(sum(x),0) FROM result;")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",stats)


@pytest.mark.parametrize("query", QUERIES)
@pytest.mark.parametrize("budget", list(range(4096,65537,256))+[98304,131072])
@pytest.mark.parametrize("control", ["", "-All"])
def test_planner_under_explicit_heap_budget(run_cli, heap_extension, budget, query, control):
    # The planner statement is silent. The final allocation exceeds every
    # configured budget, so the shell must report SQLITE_NOMEM regardless of
    # which earlier allocation first encounters the limit.
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = "-All\n" if control else ""
    sql = prefix+f".load {heap_extension}\n"+SETUP+f"SELECT heap_budget({budget});\n{query};\nSELECT hex(zeroblob(2000000));\n"
    r = run_cli("-batch", "-lookaside", "0", "0", ":memory:", stdin=sql)
    assert r.exit_code == 1
    assert r.stdout == output+f"{budget}\n"
    assert "out of memory" in r.stderr
