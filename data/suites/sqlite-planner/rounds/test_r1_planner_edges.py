import pytest

from test_r1_select_rewrites import SETUP


CASES = [
    ("VALUES(1),(2),(3)","1\n2\n3\n"),
    ("SELECT (VALUES(1),(2),(3))","1\n"),
    ("SELECT EXISTS(VALUES(1),(2),(3))","1\n"),
    ("SELECT id FROM t WHERE id IN (SELECT id FROM t NOT INDEXED UNION SELECT id FROM r LIMIT 1) ORDER BY id","1\n"),
    ("SELECT id FROM t WHERE id IN (SELECT id FROM t UNION SELECT id FROM r LIMIT 1 OFFSET 1) ORDER BY id","2\n"),
    ("SELECT id FROM t WHERE id IN (SELECT id FROM t UNION SELECT id FROM r LIMIT 1+0) ORDER BY id","1\n"),
    ("SELECT (SELECT id FROM t NOT INDEXED UNION ALL SELECT id FROM r)","1\n"),
    ("SELECT id FROM t UNION SELECT id FROM r ORDER BY id COLLATE NOCASE DESC LIMIT 2","6\n5\n"),
    ("SELECT b FROM t UNION SELECT b FROM r ORDER BY b COLLATE NOCASE DESC LIMIT 3","two\none\nfour\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION SELECT x+1 FROM q WHERE x<5 ORDER BY 1 DESC LIMIT 4) SELECT x FROM q","1\n2\n3\n4\n"),
    ("WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<5 LIMIT 0) SELECT x FROM q",""),
    ("SELECT count(*) FROM (SELECT id FROM t UNION ALL SELECT id FROM r) HAVING count(*)>3","9\n"),
    ("SELECT count(*) FROM (SELECT id FROM t UNION ALL SELECT id FROM r) ORDER BY 1","9\n"),
    ("SELECT count(*) OVER () FROM (SELECT id FROM t UNION ALL SELECT id FROM r) LIMIT 1","9\n"),
    ("SELECT a,sum(c ORDER BY b) FROM t GROUP BY a ORDER BY a","NULL|60\n1|30\n2|30\n3|50\n"),
    ("SELECT a,group_concat(DISTINCT b ORDER BY b) FROM t GROUP BY a ORDER BY a","NULL|NULL\n1|Alpine,alpha\n2|beta,bravo\n3|charlie\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT 1 FROM r WHERE r.a=t.a LIMIT 1) ORDER BY id","1\n2\n3\n4\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT count(*) FROM r WHERE r.a=t.a) ORDER BY id","1\n2\n3\n4\n5\n6\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT 1 FROM (SELECT DISTINCT a FROM r) s WHERE s.a=t.a) ORDER BY id","1\n2\n3\n4\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT 1 FROM r WHERE r.a=t.a UNION SELECT 1 FROM r WHERE r.id=t.id) ORDER BY id","1\n2\n3\n4\n"),
    ("SELECT id FROM t WHERE EXISTS(SELECT 1) ORDER BY id LIMIT 2 OFFSET 1","2\n3\n"),
    ("SELECT a FROM t GROUP BY a ORDER BY a DESC LIMIT 1 OFFSET 1","2\n"),
    ("SELECT DISTINCT a,c FROM t ORDER BY 2 DESC,1 DESC LIMIT 2","NULL|60\n3|50\n"),
    ("SELECT x.k,j.value FROM x LEFT JOIN json_each('[1,2]') j ON x.k=j.value ORDER BY x.k","1|1\n2|2\n"),
    ("SELECT j.value,x.k FROM json_each('[1,2,3]') j RIGHT JOIN x ON j.value=x.k ORDER BY x.k","1|1\n2|2\n"),
    ("SELECT x.k,z.k FROM x LEFT JOIN z ON EXISTS(SELECT 1 FROM y WHERE y.k=z.k) ORDER BY x.k,z.k","1|3\n2|3\n"),
    ("UPDATE t SET c=r.a FROM (SELECT a,id FROM r) r WHERE t.id=r.id RETURNING id,c","1|1\n2|2\n3|4\n"),
    ("SELECT id FROM t WHERE (a=1 OR a=2) COLLATE NOCASE ORDER BY id","1\n2\n3\n4\n"),
    ("SELECT id FROM t WHERE (a=1 OR a=2) AND (a=2 OR a=3) ORDER BY id","3\n4\n"),
]


@pytest.mark.parametrize("query,expected", CASES)
@pytest.mark.parametrize("disabled", [False,True])
def test_remaining_select_forms(run_cli, query, expected, disabled):
    sql = (".testctrl optimizations 0xffffffff\n" if disabled else "") + SETUP + query + ";"
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",("-All\n" if disabled else "")+expected)


@pytest.mark.parametrize("query,message", [
    ("SELECT * FROM x LEFT JOIN y ON z.k=y.k JOIN z", "ON clause references tables to its right"),
    ("SELECT * FROM json_each(z.k) j RIGHT JOIN z ON 1", "table-function argument references tables to its right"),
    ("SELECT * FROM json_each(z.k) j LEFT JOIN x ON 1 JOIN z", "table-function argument references tables to its right"),
    ("SELECT * FROM x LEFT JOIN y ON (SELECT z.k FROM t LIMIT 1)=y.k JOIN z", "ON clause references tables to its right"),
    ("SELECT * FROM x INNER OUTER JOIN y", "unknown join type: INNER OUTER"),
    ("SELECT count(*) FROM x LEFT RIGHT JOIN y ON 1 INNER JOIN z ON z.k=y.k", ""),
    ("SELECT nth_value(c,1.5) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING EXCLUDE NO OTHERS) FROM t", "second argument to nth_value must be a positive integer"),
    ("SELECT nth_value(c,'bad') OVER (ORDER BY id EXCLUDE NO OTHERS) FROM t", "near \"EXCLUDE\": syntax error"),
])
def test_planner_error_edges(run_cli, query, message):
    r = run_cli("-batch", ":memory:", stdin=SETUP + query + ";")
    if message:
        assert r.exit_code == 1
        assert message in r.stderr
    else:
        assert r.exit_code == 0
        assert r.stderr == ""
        assert r.stdout == "2\n"


def test_join_limit_and_column_limit_errors(run_cli):
    joins = "SELECT 1 FROM " + ",".join(f"t AS t{i}" for i in range(65)) + ";"
    r = run_cli("-batch", ":memory:", stdin=SETUP + joins)
    assert r.exit_code == 1
    assert "at most 64 tables in a join" in r.stderr
    r = run_cli("-batch", ":memory:", stdin=SETUP + ".limit column 2\nSELECT * FROM t;")
    assert r.exit_code == 1
    assert "too many columns in result set" in r.stderr
