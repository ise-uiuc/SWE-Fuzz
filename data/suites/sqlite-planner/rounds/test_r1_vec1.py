from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def vector_extension(tmp_path_factory):
    repo = Path(__file__).resolve().parents[4]
    library = tmp_path_factory.mktemp("vec1") / "vec1.so"
    r = subprocess.run(["cc","-shared","-fPIC","-DVEC1_TEST_SCALAR","-DNDEBUG",
                        "-I",str(repo / "src"),"-I",str(repo),
                        str(repo / "ext/vec1/vec1.c"),"-lm","-o",str(library)],
                       capture_output=True,text=True,timeout=60)
    assert r.returncode == 0, r.stderr
    return library


SETUP = """
CREATE VIRTUAL TABLE points USING vec1(vector,tag);
INSERT INTO points(rowid,vector,tag) VALUES
 (1,vec1_from_json('[1,0]'),1),(2,vec1_from_json('[2,0]'),2),(3,vec1_from_json('[3,0]'),3);
"""


@pytest.mark.parametrize("condition,expected", [
    ("tag IN (1,3,NULL)","1|1\n3|3\n"),
    ("tag IN (SELECT 1 UNION ALL SELECT 2)","1|1\n2|2\n"),
    ("tag=2","2|2\n"),
    ("tag>=2","2|2\n3|3\n"),
    ("tag<3","1|1\n2|2\n"),
    ("tag!=2","1|1\n3|3\n"),
    ("tag IS NOT NULL","1|1\n2|2\n3|3\n"),
    ("tag=2 COLLATE NOCASE","2|2\n"),
])
def test_vector_virtual_table_in_iterator(run_cli, vector_extension, condition, expected):
    sql = f".load {vector_extension}\n" + SETUP + f"SELECT rowid,tag FROM points WHERE cmd=vec1_from_json('[0,0]') AND arg=10 AND {condition} ORDER BY rowid;"
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_vector_unique_lookup_and_limit(run_cli, vector_extension):
    sql = f".load {vector_extension}\n" + SETUP + """
SELECT rowid,tag FROM points WHERE rowid=2;
SELECT rowid,tag FROM points WHERE cmd=vec1_from_json('[0,0]') LIMIT 2;
SELECT rowid,tag FROM points WHERE rowid IN (1,3) ORDER BY rowid DESC;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","2|2\n1|1\n2|2\n3|3\n1|1\n")
