import pytest

from test_r1_planner import SETUP


CASES = [
    ("UPDATE t SET c=99 WHERE id=3 RETURNING id,c", "3|99\n", "SELECT c FROM t WHERE id=3", "99\n"),
    ("UPDATE t SET c=99 WHERE a=1 RETURNING id,c", "1|99\n2|99\n", "SELECT sum(c) FROM t WHERE a=1", "198\n"),
    ("UPDATE t SET a=a+10 WHERE a BETWEEN 1 AND 2", "", "SELECT a FROM t ORDER BY id", "11\n11\n12\n12\n3\nNULL\n"),
    ("DELETE FROM t WHERE id=3 RETURNING id", "3\n", "SELECT count(*) FROM t", "5\n"),
    ("DELETE FROM t WHERE a=1 OR c=50", "", "SELECT id FROM t ORDER BY id", "3\n4\n6\n"),
    ("DELETE FROM w WHERE a=1 RETURNING a,b", "1|Alpine\n1|alpha\n", "SELECT count(*) FROM w", "3\n"),
    ("UPDATE w SET c=99 WHERE a=2 AND b='beta' RETURNING a,b,c", "2|beta|99\n", "SELECT c FROM w WHERE a=2 AND b='beta'", "99\n"),
    ("UPDATE w SET c=c+1 WHERE c>=20", "", "SELECT a,b,c FROM w ORDER BY a,b", "1|Alpine|21\n1|alpha|10\n2|beta|31\n2|bravo|NULL\n3|charlie|51\n"),
    ("CREATE TABLE saved AS SELECT a,count(*) n FROM t GROUP BY a", "", "SELECT a,n FROM saved ORDER BY a", "NULL|1\n1|2\n2|2\n3|1\n"),
    ("INSERT INTO r SELECT id,a,b FROM t WHERE id>3", "", "SELECT count(*) FROM r", "6\n"),
]


@pytest.mark.parametrize("change,returned,query,expected", CASES)
@pytest.mark.parametrize("control", ["", ".testctrl optimizations 0xffffffff\n"])
def test_dml_planner_paths(run_cli, change, returned, query, expected, control):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=control + SETUP + change + ";" + query + ";")
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",("-All\n" if control else "")+returned+expected)


def test_triggers_views_and_foreign_key_planning(run_cli):
    sql = SETUP + """
PRAGMA foreign_keys=ON;
CREATE TABLE child(id REFERENCES r(id) ON DELETE CASCADE);
INSERT INTO child VALUES(1),(1),(2);
CREATE TABLE audit(id,c);
CREATE TRIGGER tr AFTER UPDATE ON t BEGIN
 INSERT INTO audit SELECT new.id,new.c WHERE new.c>10;
 UPDATE r SET b='changed' WHERE a=new.a;
END;
CREATE VIEW v AS SELECT * FROM t;
CREATE TRIGGER vi INSTEAD OF DELETE ON v BEGIN DELETE FROM t WHERE id=old.id; END;
UPDATE t SET c=100 WHERE id IN (1,3);
DELETE FROM r WHERE id=1;
DELETE FROM v WHERE id=6;
SELECT id,c FROM audit ORDER BY id;
SELECT id,b FROM r ORDER BY id;
SELECT id FROM child ORDER BY id;
SELECT count(*) FROM t;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1|100\n3|100\n2|changed\n3|four\n2\n5\n")


def test_virtual_table_one_pass_updates(run_cli):
    sql = """
CREATE VIRTUAL TABLE boxes USING rtree(id,x0,x1);
INSERT INTO boxes VALUES (1,0,1),(2,2,3),(3,4,5);
UPDATE boxes SET x0=3,x1=4 WHERE id=2;
DELETE FROM boxes WHERE id=1;
SELECT id,x0,x1 FROM boxes ORDER BY id;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","2|3.0|4.0\n3|4.0|5.0\n")
