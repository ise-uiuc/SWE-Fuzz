import pytest


@pytest.mark.parametrize(
    "expression,description",
    [
        ("None", "None"),
        ("True", "True"),
        ("(yield 1)", "yield expression"),
        ("(yield from values)", "yield expression"),
        ("(await value)", "await expression"),
        ("[x for x in values]", "list comprehension"),
        ("{x for x in values}", "set comprehension"),
        ("{x: x for x in values}", "dict comprehension"),
        ("(x for x in values)", "generator expression"),
        ("f'{value}'", "f-string expression"),
        ("t'{value}'", "t-string expression"),
    ],
)
def test_invalid_delete_expression_name(run_cli, expression, description):
    result = run_cli("-c", "del " + expression)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: cannot delete " + description in result.stderr


def test_starred_arguments_after_keywords(run_cli):
    result = run_cli("-c", """
import ast

def capture(*args, **kwargs):
    return args, kwargs

source = 'capture(10, 20, label="ok", *[30, 40], *[50], **{"extra": 60})'
tree = ast.parse(source, mode='eval')
call = tree.body
assert [type(arg).__name__ for arg in call.args] == [
    'Constant', 'Constant', 'Starred', 'Starred'
]
assert [keyword.arg for keyword in call.keywords] == ['label', None]
assert eval(source) == ((10, 20, 30, 40, 50), {'label': 'ok', 'extra': 60})
print('arguments preserved')
"""
    )
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "arguments preserved\n", ""
    )


@pytest.mark.parametrize("outer", ["f", "t"])
@pytest.mark.parametrize("inner", ["f", "t"])
def test_invalid_conversion_after_nested_formatted_string(run_cli, outer, inner):
    source = outer + "\"{" + inner + "'{1}'!q}\""
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert (
        f"SyntaxError: {outer}-string: invalid conversion character 'q': "
        "expected 's', 'r', or 'a'"
    ) in result.stderr


@pytest.mark.parametrize("comparison", ["<", "==", "not in", "is"])
def test_comparison_in_for_target(run_cli, comparison):
    result = run_cli("-c", f"for a {comparison} b in values: pass")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: invalid syntax" in result.stderr


@pytest.mark.parametrize("source", ['["a"\n "b" 1]', '["""a\nb""" 1]'])
def test_missing_comma_after_multiline_string(run_cli, source):
    result = run_cli("-c", f"""
try:
    compile({source!r}, 'missing_comma.py', 'exec')
except SyntaxError as error:
    assert error.msg == 'invalid syntax. Perhaps you forgot a comma?'
    assert error.filename == 'missing_comma.py'
    assert error.lineno == error.end_lineno == 2
    assert error.offset == 2
    print(error.msg)
else:
    raise AssertionError('missing comma was accepted')
"""
    )
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "invalid syntax. Perhaps you forgot a comma?\n", ""
    )
