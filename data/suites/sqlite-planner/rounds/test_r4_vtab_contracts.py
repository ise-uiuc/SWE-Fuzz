from pathlib import Path
import subprocess

import pytest

from test_r2_vtab import SOURCE


@pytest.fixture(scope="module")
def wide_probe_extension(tmp_path_factory):
    directory = tmp_path_factory.mktemp("wideprobe")
    repo = Path(__file__).resolve().parents[4]
    schema = "CREATE TABLE x(a INT,b INT,c TEXT COLLATE NOCASE,"+",".join(f"c{i} INT" for i in range(3,70))+",PRIMARY KEY(a,c69)) WITHOUT ROWID"
    source = SOURCE.replace("CREATE TABLE x(a INT PRIMARY KEY,b INT,c TEXT COLLATE NOCASE) WITHOUT ROWID", schema)
    source = source.replace("int mode=((Table*)tab)->mode, n=0;", """int mode=((Table*)tab)->mode, n=0;
  /* Out-of-range constraint numbers have a documented NULL result. */
  if(sqlite3_vtab_collation(p,-1)!=0 || sqlite3_vtab_collation(p,p->nConstraint)!=0)
    return SQLITE_ERROR;
  if((mode&256)!=0){
    for(int i=0;i<p->nConstraint;i++){
      if(!p->aConstraint[i].usable)return SQLITE_ERROR;
    }
  }
""")
    source = source.replace("p->idxStr=sqlite3_str_finish(s);", """if((mode&128)!=0 && n==0){
    sqlite3_free(sqlite3_str_finish(s));return SQLITE_CONSTRAINT;
  }
  p->idxStr=sqlite3_str_finish(s);""")
    path = directory / "wideprobe.c"
    path.write_text("#include <stdio.h>\n"+source)
    library = directory / "wideprobe.so"
    built = subprocess.run(["cc","-shared","-fPIC","-I",str(repo),"-I",str(repo/"src"),str(path),"-o",str(library)],capture_output=True,text=True,timeout=30)
    assert built.returncode == 0, built.stderr
    return library


@pytest.mark.parametrize("mode", [4096,4098,4100,4102,4224,4226])
@pytest.mark.parametrize("query,expected", [
    ("SELECT a,c69 FROM v WHERE a=2 ORDER BY a", "2|2\n"),
    ("SELECT l.x,v.a,v.c69 FROM l RIGHT JOIN v ON v.a=l.x WHERE v.a>1 ORDER BY v.a", "2|2|2\nNULL|3|3\nNULL|4|4\nNULL|5|5\n"),
    ("SELECT a,c69 FROM v WHERE a IN (1,3,5) ORDER BY c69 DESC", "5|5\n3|3\n1|1\n"),
    ("SELECT DISTINCT a,c69 FROM v WHERE a>=1 ORDER BY a", "1|1\n2|2\n3|3\n4|4\n5|5\n"),
])
def test_wide_virtual_composite_primary_key(run_cli, wide_probe_extension, mode, query, expected):
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=f"""
.load {wide_probe_extension} sqlite3_branchprobe_init
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE l(x); INSERT INTO l VALUES(1),(2);
{query};
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",expected)


@pytest.mark.parametrize("mode", [128,130,4224])
def test_virtual_module_requires_a_usable_constraint(run_cli, wide_probe_extension, mode):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {wide_probe_extension} sqlite3_branchprobe_init
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE l(x); INSERT INTO l VALUES(2);
CREATE TABLE r(y); INSERT INTO r VALUES(20);
CREATE TABLE s(z); INSERT INTO s VALUES(2);
SELECT v.a FROM v,l,r,s WHERE v.a=l.x AND v.b=r.y AND v.a=s.z;
""")
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","2\n")


@pytest.mark.parametrize("mode", [128,4224])
def test_virtual_module_without_a_viable_scan(run_cli, wide_probe_extension, mode):
    result = run_cli("-batch", ":memory:", stdin=f".load {wide_probe_extension} sqlite3_branchprobe_init\nCREATE VIRTUAL TABLE v USING branchprobe({mode}); SELECT a FROM v;")
    assert result.exit_code == 1
    assert "no query solution" in result.stderr


@pytest.mark.parametrize("mode", [256,258,4352])
def test_virtual_error_during_alternative_prerequisite_search(run_cli, wide_probe_extension, mode):
    result = run_cli("-batch", ":memory:", stdin=f"""
.load {wide_probe_extension} sqlite3_branchprobe_init
CREATE VIRTUAL TABLE v USING branchprobe({mode});
CREATE TABLE l(x); INSERT INTO l VALUES(2);
CREATE TABLE r(y); INSERT INTO r VALUES(20);
CREATE TABLE s(z); INSERT INTO s VALUES(2);
SELECT v.a FROM v,l,r,s WHERE v.a=l.x AND v.b=r.y AND v.a=s.z;
""")
    assert result.exit_code == 1
    assert "SQL logic error" in result.stderr
