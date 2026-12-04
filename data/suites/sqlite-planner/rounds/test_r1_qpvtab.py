from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def planner_extension(tmp_path_factory):
    # SQLite ships this read-only extension to expose xBestIndex constraints.
    repo = Path(__file__).resolve().parents[4]
    directory = tmp_path_factory.mktemp("qpvtab")
    library = directory / "qpvtab.so"
    built = subprocess.run(["cc","-shared","-fPIC","-I",str(repo / "src"),
                            "-I",str(repo),str(repo / "ext/misc/qpvtab.c"),
                            "-o",str(library)],capture_output=True,text=True,timeout=30)
    assert built.returncode == 0, built.stderr
    return library


@pytest.mark.parametrize("condition,column,op,rhs", [
    ("a=19","a",2,"19"),
    ("a>4.5","a",4,"4.5"),
    ("a>=4","a",32,"4"),
    ("a<9","a",16,"9"),
    ("a<=9","a",8,"9"),
    ("a!=x'aabb'","a",68,"x'aabb'"),
    ("a IS NULL","a",71,""),
    ("a IS NOT NULL","a",70,""),
    ("a IS 3","a",72,"3"),
    ("a IS NOT 3","a",69,"3"),
    ("a LIKE '%hi'","a",65,"'%hi'"),
    ("a GLOB '*hi'","a",66,"'*hi'"),
    ("a MATCH 'hi'","a",64,"'hi'"),
    ("a REGEXP 'hi'","a",67,"'hi'"),
    ("a=abs(-3)","a",2,""),
    ("a=@parameter","a",2,""),
])
def test_extension_constraint_rhs(run_cli, planner_extension, condition, column, op, rhs):
    sql = f"""
.load {planner_extension}
.parameter set @parameter 3
SELECT cn,op,rhs FROM qpvtab WHERE {condition} AND vn='aConstraint' AND cn='{column}' ORDER BY ix;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",f"{column}|{op}|{rhs}\n")


@pytest.mark.parametrize("flags", [0,1,2,3,4,5,6,7])
def test_extension_order_by_and_limit_metadata(run_cli, planner_extension, flags):
    sql = f"""
.load {planner_extension}
SELECT ix FROM qpvtab({flags}) WHERE vn='idxNum';
SELECT ix FROM qpvtab({flags}) WHERE vn='orderByConsumed' ORDER BY a;
SELECT cn,op,rhs FROM qpvtab({flags}) WHERE vn='aConstraint' AND op IN (73,74) LIMIT 20 OFFSET 0;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",f"{flags}\n{1 if flags & 2 else 0}\n|74|0\n|73|20\n")


def test_extension_vector_constraints(run_cli, planner_extension):
    sql = f"""
.load {planner_extension}
SELECT cn,op,rhs FROM qpvtab(1) WHERE (a,b)>(0,0) AND vn='aConstraint' AND cn='a';
SELECT cn,op,rhs FROM qpvtab(1) WHERE (a,b)<(2,2) AND vn='aConstraint' AND cn='a';
SELECT ix FROM qpvtab WHERE a IN (1,2) AND vn='nConstraint';
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","a|32|\na|8|\n2\n2\n")
