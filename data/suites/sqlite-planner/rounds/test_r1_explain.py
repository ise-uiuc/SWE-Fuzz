import pytest

from test_r1_planner import CASES, SETUP


@pytest.mark.parametrize("query,expected", CASES)
def test_eqp_query_results(run_cli, query, expected):
    r = run_cli("-batch", "-nullvalue", "NULL", ":memory:", stdin=SETUP + "\n.eqp on\n" + query + ";\n")
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    lines = r.stdout.splitlines(keepends=True)
    assert lines[0] == "QUERY PLAN\n"
    result = "".join(line for line in lines if line != "QUERY PLAN\n" and not line.startswith(("|", "`", " ")))
    assert result == expected


def test_full_explain_and_query_plan(run_cli, tmp_path):
    plan = tmp_path / "plan.txt"
    script = SETUP + f"""
.output {plan}
.eqp full
SELECT id FROM t WHERE a=2 ORDER BY id;
.eqp off
.output stdout
SELECT id FROM t WHERE a=2 ORDER BY id;
"""
    r = run_cli("-batch", ":memory:", stdin=script, cwd=tmp_path)
    assert (r.exit_code, r.stderr, r.stdout) == (0, "", "3\n4\n")
    output = plan.read_text()
    assert "SEARCH t USING COVERING INDEX ta (a=?)" in output
    assert "USE TEMP B-TREE FOR ORDER BY" in output
    assert "Init" in output and "Halt" in output and "ResultRow" in output
    assert output.endswith("3\n4\n")
