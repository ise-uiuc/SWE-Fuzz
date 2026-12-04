import pytest


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le"])
@pytest.mark.parametrize("placeholder", ["?", "?1", ":p"])
def test_like_anonymous_and_numbered_parameters(run_cli, encoding, placeholder):
    binding = "?1" if placeholder.startswith("?") else ":p"
    sql = f"""
PRAGMA encoding='{encoding}';
CREATE TABLE t(id INTEGER PRIMARY KEY,v TEXT);
INSERT INTO t VALUES(1,'alpha'),(2,'Alpine'),(3,'beta');
CREATE INDEX ti ON t(v COLLATE NOCASE);
.parameter init
INSERT INTO temp.sqlite_parameters VALUES('{binding}','al%');
SELECT id FROM t WHERE v LIKE {placeholder} ORDER BY id;
UPDATE temp.sqlite_parameters SET value='be%';
SELECT id FROM t WHERE v LIKE {placeholder} ORDER BY id;
"""
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","1\n2\n3\n")


@pytest.mark.parametrize("affinity", ["TEXT", "NUMERIC", ""])
def test_glob_prefix_whose_upper_bound_is_numeric(run_cli, affinity):
    # Incrementing the last prefix byte changes '/' into the digit '0'.
    sql = f"""
CREATE TABLE t(id INTEGER PRIMARY KEY,v {affinity});
INSERT INTO t VALUES(1,'/path'),(2,'/'),(3,'0'),(4,'!x'),(5,'12.3');
CREATE INDEX ti ON t(v);
SELECT id FROM t WHERE v GLOB '/*' ORDER BY id;
SELECT id FROM t WHERE v GLOB '12.*' ORDER BY id;
"""
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","1\n2\n5\n")


def test_right_join_text_primary_key_with_nocase_collation(run_cli):
    sql = """
CREATE TABLE l(k TEXT); INSERT INTO l VALUES('x'),('z');
CREATE TABLE r(k TEXT COLLATE NOCASE PRIMARY KEY,v) WITHOUT ROWID;
INSERT INTO r VALUES('X',10),('y',20);
SELECT l.k,r.k,r.v FROM l RIGHT JOIN r ON r.k=l.k ORDER BY r.k;
SELECT l.k,r.k,r.v FROM l FULL JOIN r ON r.k=l.k ORDER BY coalesce(r.k,l.k);
"""
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (
        0,"","x|X|10\nNULL|y|20\nx|X|10\nNULL|y|20\nz|NULL|NULL\n")


def test_left_join_index_scan_with_nulls_last(run_cli):
    sql = """
CREATE TABLE l(id INTEGER PRIMARY KEY); INSERT INTO l VALUES(1),(2);
CREATE TABLE r(k,v); INSERT INTO r VALUES(NULL,'n'),(2,'b'),(1,'a');
CREATE INDEX rk ON r(k);
SELECT l.id,r.k,r.v FROM l LEFT JOIN r INDEXED BY rk ON 1 ORDER BY l.id,r.k NULLS LAST;
"""
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (
        0,"","1|1|a\n1|2|b\n1|NULL|n\n2|1|a\n2|2|b\n2|NULL|n\n")


@pytest.mark.parametrize("definition", [
    "PARTITION BY a ORDER BY b ROWS BETWEEN CURRENT ROW AND 1 PRECEDING",
    "PARTITION BY a ORDER BY b ROWS BETWEEN 1 FOLLOWING AND 1 PRECEDING",
])
def test_named_window_invalid_frame_cleanup(run_cli, definition):
    result = run_cli("-batch", ":memory:", stdin=
                     "CREATE TABLE t(a,b); SELECT sum(b) OVER w FROM t WINDOW w AS (" + definition + ");")
    assert result.exit_code == 1
    assert "unsupported frame specification" in result.stderr


def test_no_from_select_distinct_order_and_compound_offset(run_cli):
    sql = """
SELECT DISTINCT 3 ORDER BY 1;
SELECT DISTINCT 3 ORDER BY 1 LIMIT 1 OFFSET 1;
VALUES(1),(2),(3);
SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 LIMIT 2 OFFSET 1;
SELECT sum(1) FILTER(WHERE 0),max(1) FILTER(WHERE 0);
"""
    result = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"","3\n1\n2\n3\n2\n3\nNULL|NULL\n")
