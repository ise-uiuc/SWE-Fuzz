import re

import pytest


VALUES = ["alpha","Alpine","a_b","a%b","a\\b","@tag","@other","ÿtail","123","12x","-7","/path","äx","abc","ab","", "�bad"]
PATTERNS = ["al%","a_%","a\\_%","a\\%%","a\\\\%","@%","ÿ%","12%","-%","/%","ä%","ab","", "\\", "%a", "�%"]


def quote(text):
    return "'" + text.replace("'", "''") + "'"


def like_matches(text, pattern):
    pieces = []
    escaped = False
    for char in pattern:
        if escaped:
            pieces.append(re.escape(char))
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "%":
            pieces.append(".*")
        elif char == "_":
            pieces.append(".")
        else:
            pieces.append(re.escape(char))
    return not escaped and re.fullmatch("".join(pieces),text,flags=re.IGNORECASE|re.ASCII|re.DOTALL) is not None


@pytest.mark.parametrize("encoding", ["UTF-8","UTF-16le","UTF-16be"])
@pytest.mark.parametrize("affinity", ["TEXT","NUMERIC",""])
@pytest.mark.parametrize("bound", [False,True])
@pytest.mark.parametrize("qpsg", [False,True])
def test_like_prefix_parameters_and_encoding(run_cli, encoding, affinity, bound, qpsg):
    sql = (".dbconfig enable_qpsg 1\n" if qpsg else "") + f"PRAGMA encoding='{encoding}'; CREATE TABLE t(id INTEGER PRIMARY KEY,v {affinity});\n"
    sql += "INSERT INTO t VALUES " + ",".join(f"({i},{quote(v)})" for i,v in enumerate(VALUES,1)) + ";\n"
    sql += "CREATE INDEX ti ON t(v COLLATE NOCASE);\n.parameter init\n"
    expected = "        enable_qpsg on\n" if qpsg else ""
    for pattern in PATTERNS:
        operand = quote(pattern)
        if bound:
            sql += f"INSERT OR REPLACE INTO temp.sqlite_parameters VALUES('@pattern',{operand});\n"
            operand = "@pattern"
        sql += f"SELECT id FROM t WHERE v LIKE {operand} ESCAPE '\\' ORDER BY id;\n"
        expected += "".join(f"{i}\n" for i,v in enumerate(VALUES,1) if like_matches(v,pattern))
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"",expected)


def test_invalid_utf8_and_numeric_patterns(run_cli):
    sql = """
CREATE TABLE t(id INTEGER PRIMARY KEY,v);
CREATE INDEX ti ON t(v COLLATE NOCASE);
INSERT INTO t VALUES(1,CAST(x'61ff' AS TEXT)),(2,'abc'),(3,-7),(4,123);
.parameter init
INSERT INTO temp.sqlite_parameters VALUES('@p',CAST(x'61ff25' AS TEXT));
SELECT id FROM t WHERE v LIKE @p ORDER BY id;
UPDATE temp.sqlite_parameters SET value=12 WHERE key='@p';
SELECT id FROM t WHERE v LIKE @p ORDER BY id;
UPDATE temp.sqlite_parameters SET value=NULL WHERE key='@p';
SELECT id FROM t WHERE v LIKE @p ORDER BY id;
SELECT id FROM t WHERE (v||'') LIKE '-%' ORDER BY id;
SELECT id FROM t WHERE v LIKE '/%' ORDER BY id;
"""
    r = run_cli("-batch", ":memory:", stdin=sql)
    assert (r.exit_code,r.stderr,r.stdout) == (0,"","1\n3\n")
