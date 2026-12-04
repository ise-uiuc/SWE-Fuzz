import itertools

import pytest


@pytest.mark.parametrize("dimensions", [4,6,8])
@pytest.mark.parametrize("reverse_indexes", [False, True])
@pytest.mark.parametrize("control", ["", "-StarQuery", "-Transitive", "-AutomaticIndex"])
def test_or_search_with_many_incomparable_join_prerequisites(run_cli, dimensions, reverse_indexes, control):
    # Different indexes can satisfy each OR arm using different subsets
    # of the joined tables. Statistics make the choices have distinct costs.
    if control=="-AutomaticIndex":
        prefix = "PRAGMA automatic_index=OFF;\n"
        output = ""
    else:
        prefix = f".testctrl optimizations {control}\n" if control else ""
        output = f"+All {control}\n" if control else ""
    columns = ",".join(f"a{i} INTEGER" for i in range(dimensions))
    sql = prefix+f"CREATE TABLE t(id INTEGER PRIMARY KEY,{columns},payload); INSERT INTO t VALUES(1,"+",".join("1" for _ in range(dimensions))+",'match');\n"
    for i in range(dimensions):
        sql += f"CREATE TABLE d{i}(x INTEGER); INSERT INTO d{i} VALUES(1); CREATE INDEX dx{i} ON d{i}(x);\n"
    indexes = list(itertools.permutations(range(dimensions),2))
    if reverse_indexes:
        indexes.reverse()
    for first,second in indexes:
        sql += f"CREATE INDEX ix{first}_{second} ON t(a{first},a{second});\n"
    sql += "ANALYZE;\nUPDATE sqlite_stat1 SET stat='100000 1' WHERE tbl!='t';\n"
    for first,second in indexes:
        sql += f"UPDATE sqlite_stat1 SET stat='10000000 {10**(1+first%4)} {1+second}' WHERE idx='ix{first}_{second}';\n"
    sql += "ANALYZE sqlite_schema;\n"
    arms = []
    for shift in [0,1,2]:
        equalities = [f"t.a{i}=d{(i+shift)%dimensions}.x" for i in range(dimensions)]
        arms.append("("+" AND ".join(equalities)+")")
    from_clause = "t,"+",".join(f"d{i}" for i in range(dimensions))
    sql += f"SELECT t.id,t.payload FROM {from_clause} WHERE "+" OR ".join(arms)+" ORDER BY t.id;"
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",output+"1|match\n")


@pytest.mark.parametrize("join", ["JOIN", "CROSS JOIN", "LEFT JOIN"])
@pytest.mark.parametrize("self_join", [False,True])
@pytest.mark.parametrize("control", ["", "-StarQuery", "-OrderByIdxJoin"])
def test_star_query_boundaries_with_self_and_outer_joins(run_cli, join, self_join, control):
    prefix = f".testctrl optimizations {control}\n" if control else ""
    output = f"+All {control}\n" if control else ""
    sql = prefix+"CREATE TABLE fact(id INTEGER PRIMARY KEY,a,b,c,d); INSERT INTO fact VALUES(1,1,1,1,1);\n"
    for name in "abcd":
        sql += f"CREATE TABLE {name}(id INTEGER PRIMARY KEY,v); INSERT INTO {name} VALUES(1,'{name}');\n"
    sql += "CREATE INDEX fa ON fact(a); CREATE INDEX fb ON fact(b); CREATE INDEX fc ON fact(c); CREATE INDEX fd ON fact(d); ANALYZE;\n"
    sql += "UPDATE sqlite_stat1 SET stat='1000000 1' WHERE tbl='fact'; ANALYZE sqlite_schema;\n"
    sql += f"SELECT fact.id FROM a {join} fact ON fact.a=a.id JOIN b ON fact.b=b.id JOIN c ON fact.c=c.id JOIN d ON fact.d=d.id"
    if self_join:
        sql += " JOIN fact other ON other.id=fact.id"
    sql += " ORDER BY fact.id;"
    result = run_cli("-batch", ":memory:", stdin=sql)
    assert (result.exit_code,result.stderr,result.stdout) == (0,"",output+"1\n")
