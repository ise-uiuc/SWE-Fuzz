"""Planner contracts exercised through the shell's loadable-extension interface."""
from pathlib import Path
import subprocess

import pytest


SOURCE = r'''
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
#include <stdlib.h>
#include <string.h>
typedef struct { sqlite3_vtab base; int mode; } Table;
typedef struct { sqlite3_vtab_cursor base; int mask, row; } Cursor;
static int connect(sqlite3 *db,void *aux,int argc,const char *const*argv,
                   sqlite3_vtab **out,char **err){
  Table *t=sqlite3_malloc(sizeof(*t));
  memset(t,0,sizeof(*t)); t->mode=argc>3 ? atoi(argv[3]) : 0;
  int rc=sqlite3_declare_vtab(db, t->mode&4096 ?
    "CREATE TABLE x(a INT PRIMARY KEY,b INT,c TEXT COLLATE NOCASE) WITHOUT ROWID" :
    "CREATE TABLE x(a INT,b INT,c TEXT COLLATE NOCASE)");
  if(rc){sqlite3_free(t);return rc;} *out=&t->base; return SQLITE_OK;
}
static int disconnect(sqlite3_vtab *t){sqlite3_free(t);return SQLITE_OK;}
static int best(sqlite3_vtab *tab,sqlite3_index_info *p){
  int mode=((Table*)tab)->mode, n=0;
  if(mode==106)return SQLITE_NOMEM;
  if(mode==107)return SQLITE_ERROR;
  if(mode==104){tab->zErrMsg=sqlite3_mprintf("probe rejected plan");return SQLITE_ERROR;}
  if(mode==105)return SQLITE_CONSTRAINT;
  if(mode==100 && p->nConstraint){p->aConstraintUsage[0].argvIndex=p->nConstraint+1;return SQLITE_OK;}
  if(mode==101 && p->nConstraint>1){p->aConstraintUsage[0].argvIndex=1;p->aConstraintUsage[1].argvIndex=1;return SQLITE_OK;}
  if(mode==102 && p->nConstraint>1){p->aConstraintUsage[0].argvIndex=2;return SQLITE_OK;}
  if(mode==103){
    for(int i=0;i<p->nConstraint;i++)if(!p->aConstraint[i].usable){p->aConstraintUsage[i].argvIndex=1;return SQLITE_OK;}
  }
  sqlite3_str *s=sqlite3_str_new(0);
  for(int i=0;i<p->nConstraint;i++){
    int col=p->aConstraint[i].iColumn, op=p->aConstraint[i].op;
    int isIn=sqlite3_vtab_in(p,i,-1);
    if(isIn){sqlite3_vtab_in(p,i,1);sqlite3_vtab_in(p,i,0);}
    const char *coll=sqlite3_vtab_collation(p,i);
    if(!coll){sqlite3_str_reset(s);sqlite3_free(sqlite3_str_finish(s));return SQLITE_ERROR;}
    if(!p->aConstraint[i].usable)continue;
    if(col>1 && op!=73 && op!=74)continue;
    if(op==73 || op==74){if(!(mode&4))continue;}
    else if(op!=2 && op!=4 && op!=8 && op!=16 && op!=32 && op!=150)continue;
    p->aConstraintUsage[i].argvIndex=++n;
    p->aConstraintUsage[i].omit=(mode&2)!=0 || op==73 || op==74;
    if(isIn && (mode&1))sqlite3_vtab_in(p,i,1);
    sqlite3_str_appendf(s,"%d/%d/%d,",col,op,isIn && (mode&1));
  }
  p->idxStr=sqlite3_str_finish(s);p->needToFreeIdxStr=1;
  p->estimatedCost=n ? 1 : 100000; p->estimatedRows=5;
  if(mode&8)p->idxFlags=SQLITE_INDEX_SCAN_UNIQUE;
  if(mode&16)p->idxFlags|=SQLITE_INDEX_SCAN_HEX;
  p->idxNum=31;
  return SQLITE_OK;
}
static int openCursor(sqlite3_vtab *t,sqlite3_vtab_cursor **out){
  Cursor *c=sqlite3_malloc(sizeof(*c));memset(c,0,sizeof(*c));*out=&c->base;return SQLITE_OK;
}
static int closeCursor(sqlite3_vtab_cursor *c){sqlite3_free(c);return SQLITE_OK;}
static int next(sqlite3_vtab_cursor *cur){
  Cursor *c=(Cursor*)cur;
  do{c->row++;}while(c->row<=5 && !(c->mask&(1<<c->row)));
  return SQLITE_OK;
}
static int filter(sqlite3_vtab_cursor *cur,int num,const char *str,int argc,sqlite3_value **argv){
  Cursor *c=(Cursor*)cur;c->mask=62;c->row=0;
  int offset=0,limit=5;
  for(int i=0;i<argc;i++){
    int col,op,in;sscanf(str,"%d/%d/%d",&col,&op,&in);str=strchr(str,',')+1;
    if(op==73){limit=sqlite3_value_int(argv[i]);if(limit<0)limit=5;continue;}
    if(op==74){offset=sqlite3_value_int(argv[i]);if(offset<0)offset=0;continue;}
    int keep=0;
    sqlite3_value *value=argv[i];
    if(in)sqlite3_vtab_in_first(argv[i],&value);
    do{
      if(value && sqlite3_value_type(value)!=SQLITE_NULL){
        int rhs=sqlite3_value_int(value);
        for(int row=1;row<=5;row++){
          int lhs=col==1 ? row*10 : row;
          if(((op==2||op==150)&&lhs==rhs) || (op==4&&lhs>rhs) || (op==8&&lhs<=rhs)
             || (op==16&&lhs<rhs) || (op==32&&lhs>=rhs))keep|=1<<row;
        }
      }
      if(in)sqlite3_vtab_in_next(argv[i],&value);
    }while(in && value);
    c->mask&=keep;
  }
  int seen=0,kept=0;
  for(int row=1;row<=5;row++)if(c->mask&(1<<row)){
    if(seen++<offset || kept>=limit)c->mask&=~(1<<row);else kept++;
  }
  return next(cur);
}
static int eof(sqlite3_vtab_cursor *cur){return ((Cursor*)cur)->row>5;}
static int column(sqlite3_vtab_cursor *cur,sqlite3_context *ctx,int col){
  int row=((Cursor*)cur)->row;
  if(col==2)sqlite3_result_text(ctx,"X",1,SQLITE_STATIC);
  else sqlite3_result_int(ctx,col==1 ? row*10 : row);
  return SQLITE_OK;
}
static int rowid(sqlite3_vtab_cursor *cur,sqlite3_int64 *id){*id=((Cursor*)cur)->row;return SQLITE_OK;}
static void equal(sqlite3_context *ctx,int n,sqlite3_value **v){
  sqlite3_result_int(ctx,sqlite3_value_int(v[0])==sqlite3_value_int(v[1]));
}
static int find(sqlite3_vtab *t,int n,const char *name,
                void (**fn)(sqlite3_context*,int,sqlite3_value**),void **arg){
  if(n==2 && sqlite3_stricmp(name,"probe_equal")==0){*fn=equal;*arg=0;return 150;}
  return 0;
}
static sqlite3_module module={.iVersion=3,.xCreate=connect,.xConnect=connect,
 .xBestIndex=best,.xDisconnect=disconnect,.xDestroy=disconnect,.xOpen=openCursor,
 .xClose=closeCursor,.xFilter=filter,.xNext=next,.xEof=eof,.xColumn=column,
 .xRowid=rowid,.xFindFunction=find};
int sqlite3_branchprobe_init(sqlite3 *db,char **err,const sqlite3_api_routines *api){
  SQLITE_EXTENSION_INIT2(api);
  sqlite3_overload_function(db,"probe_equal",2);
  return sqlite3_create_module(db,"branchprobe",&module,0);
}
'''


@pytest.fixture(scope="module")
def probe_extension(tmp_path_factory):
    repo = Path(__file__).resolve().parents[4]
    directory = tmp_path_factory.mktemp("branchprobe")
    source = directory / "branchprobe.c"
    source.write_text('#include <stdio.h>\n' + SOURCE)
    library = directory / "branchprobe.so"
    result = subprocess.run(
        ["cc", "-shared", "-fPIC", "-I", str(repo), "-I", str(repo / "src"),
         str(source), "-o", str(library)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return library


@pytest.mark.parametrize("mode", [0, 1, 2, 3, 4, 5, 6, 7, 16, 4096, 4097, 4098])
@pytest.mark.parametrize("query,expected", [
    ("SELECT a FROM v WHERE a IN (1,3,5,NULL) ORDER BY a", "1\n3\n5\n"),
    ("SELECT a FROM v WHERE (a,b) IN (VALUES(1,10),(3,30),(5,99)) ORDER BY a", "1\n3\n"),
    ("SELECT a FROM v WHERE a IN (SELECT a FROM v WHERE a<4) ORDER BY a", "1\n2\n3\n"),
    ("CREATE TABLE rhs(x INTEGER PRIMARY KEY); INSERT INTO rhs VALUES(1),(3); SELECT a FROM v WHERE a IN (SELECT x FROM rhs) ORDER BY a", "1\n3\n"),
    ("SELECT a FROM v WHERE a IN (1,3,5) AND b IN (10,20,30) ORDER BY a", "1\n3\n"),
    ("SELECT a FROM v LIMIT 2 OFFSET 1", "2\n3\n"),
    ("SELECT a FROM v LIMIT 1+1 OFFSET abs(-1)", "2\n3\n"),
    ("SELECT a FROM v LIMIT -1 OFFSET -2", "1\n2\n3\n4\n5\n"),
    ("SELECT a FROM v WHERE PROBE_EQUAL(a,3)", "3\n"),
    ("SELECT count(*) FROM v WHERE probe_equal(a,a)", "5\n"),
    ("SELECT count(*) FROM v WHERE a!=b", "5\n"),
    ("SELECT a FROM v WHERE a IN (1,2,3) LIMIT 1 OFFSET 1", "2\n"),
    ("SELECT a FROM v WHERE b=30 AND a>=2 LIMIT 1", "3\n"),
    ("SELECT a FROM v ORDER BY 'constant',a COLLATE BINARY", "1\n2\n3\n4\n5\n"),
    ("SELECT a FROM v ORDER BY c COLLATE NOCASE,a", "1\n2\n3\n4\n5\n"),
    ("SELECT a FROM v ORDER BY rowid COLLATE NOCASE", "1\n2\n3\n4\n5\n"),
])
def test_consumed_and_rechecked_virtual_constraints(run_cli, probe_extension, mode, query, expected):
    if mode & 4096 and "rowid" in query:
        query = query.replace("rowid", "a")
    result = run_cli("-batch", ":memory:", stdin=
                     f".load {probe_extension}\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\n{query};")
    assert (result.exit_code, result.stderr, result.stdout) == (0, "", expected)


@pytest.mark.parametrize("mode,query,message", [
    (100, "SELECT a FROM v WHERE a=1", "v.xBestIndex malfunction"),
    (101, "SELECT a FROM v WHERE a=1 AND b=10", "v.xBestIndex malfunction"),
    (102, "SELECT a FROM v WHERE a=1 AND b=10", "v.xBestIndex malfunction"),
    (103, "CREATE TABLE q(x); INSERT INTO q VALUES(2); SELECT v.a FROM v,q WHERE v.a=q.x", "v.xBestIndex malfunction"),
    (104, "SELECT a FROM v", "probe rejected plan"),
    (105, "SELECT a FROM v", "no query solution"),
    (106, "SELECT a FROM v", "out of memory"),
    (106, "SELECT count(*) FROM v GROUP BY a", "out of memory"),
    (106, "SELECT sum(a) FROM v", "out of memory"),
    (106, "SELECT row_number() OVER () FROM v", "out of memory"),
    (106, "WITH q AS MATERIALIZED (SELECT a FROM v) SELECT a FROM q", "out of memory"),
    (107, "SELECT a FROM v", "SQL logic error"),
])
def test_virtual_best_index_errors(run_cli, probe_extension, mode, query, message):
    result = run_cli("-batch", ":memory:", stdin=
                     f".load {probe_extension}\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\n{query};")
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize("mode", [0,1,2,3,4096])
@pytest.mark.parametrize("where", ["v.a=l.x AND v.b=r.y", "v.a=l.x AND v.b=r.y AND v.a IN (1,2,3)", "v.a IN (1,2,3) AND v.b=r.y"])
def test_virtual_table_join_prerequisite_subsets(run_cli, probe_extension, mode, where):
    sql = f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE l(x); INSERT INTO l VALUES(1),(2),(3);
CREATE TABLE r(y); INSERT INTO r VALUES(20),(30);
SELECT count(*) FROM l,v,r WHERE {where};
"""
    result = run_cli("-batch", ":memory:", stdin=sql)
    expected = "6\n" if where.startswith("v.a IN") else "2\n"
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("mode", [0,2])
def test_virtual_table_more_than_sixteen_constraints(run_cli, probe_extension, mode):
    # All bounds are true for the five rows; every bound is a distinct term.
    condition = " AND ".join(f"a>={-i}" for i in range(20))
    result = run_cli("-batch", ":memory:", stdin=
                     f".load {probe_extension}\nCREATE VIRTUAL TABLE v USING branchprobe({mode});\nSELECT count(*) FROM v WHERE {condition};")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","5\n")


@pytest.mark.parametrize("mode", [0,2,8,4096])
def test_virtual_auxiliary_constraint_in_outer_join(run_cli, probe_extension, mode):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
.load {probe_extension}
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE l(x); INSERT INTO l VALUES(2),(9);
SELECT l.x,v.a FROM l LEFT JOIN v ON probe_equal(v.a,l.x) ORDER BY l.x;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","2|2\n9|NULL\n")
