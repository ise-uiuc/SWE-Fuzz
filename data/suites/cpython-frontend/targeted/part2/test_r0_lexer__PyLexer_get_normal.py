import pytest


def test_formfeed_between_tokens(run_cli):
    result = run_cli('-c', 'value =\f40 +\f2\nprint(value)')
    assert (result.exit_code, result.stdout, result.stderr) == (0, '42\n', '')


def test_type_comment_prefix_and_inline_ignore(run_cli):
    result = run_cli('-c', r'''
import ast
source = '# typo: ordinary comment\nx = 1 # type: ignore[assignment]\ny = 2 # type: int\n'
tree = ast.parse(source, type_comments=True)
assert [(item.lineno, item.tag) for item in tree.type_ignores] == [(2, '[assignment]')]
assert tree.body[0].type_comment is None
assert tree.body[1].type_comment == 'int'
print('comments verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'comments verified\n', '')


def test_interactive_compound_statement_stops_and_resumes(run_cli):
    result = run_cli('-q', '-i', stdin='if True:\n    value = 42\n\nprint(value)\n')
    assert result.exit_code == 0
    assert result.stdout == '42\n'
    assert result.stderr == '>>> ... ... >>> >>> \n'


def test_interactive_error_pass_stops_before_next_command(run_cli):
    # The diagnostic pass parses the standalone case farther than the first
    # pass, but must stop instead of reading the following REPL command.
    result = run_cli('-q', '-i', stdin='case x:\nprint("recovered")\n')
    assert result.exit_code == 0
    assert result.stdout == 'recovered\n'
    assert 'IndentationError: expected an indented block' in result.stderr
    assert result.stderr.count('Error:') == 1, result.stderr


def test_tokenize_unmatched_closer_in_extra_token_mode(run_cli):
    result = run_cli('-c', r'''
import io, tokenize, token
tokens = list(tokenize.generate_tokens(io.StringIO(')\n').readline))
assert [(item.type, item.string) for item in tokens] == [
    (token.OP, ')'), (token.NEWLINE, '\n'), (token.ENDMARKER, '')]
print('closer verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'closer verified\n', '')


@pytest.mark.parametrize('source, message', [
    ('[1)', "closing parenthesis ')' does not match opening parenthesis '['"),
    ('f"{(1]}"', "closing parenthesis ']' does not match opening parenthesis '('"),
    ('f"{ {1) }"', "closing parenthesis ')' does not match opening parenthesis '{'"),
])
def test_mismatched_delimiter_diagnostics(run_cli, source, message):
    result = run_cli('-c', source)
    assert result.exit_code == 1
    assert result.stdout == ''
    assert result.stderr.splitlines()[-1] == 'SyntaxError: ' + message


@pytest.mark.parametrize('prefix', ['f', 't'])
def test_extra_tokens_reject_brace_after_mismatched_replacement_closer(run_cli, prefix):
    result = run_cli('-c', f'''
import io, tokenize
source = { (prefix + '"{1)}}"')!r}
try:
    list(tokenize.generate_tokens(io.StringIO(source).readline))
except tokenize.TokenError as exc:
    assert exc.args[0] == { (prefix + "-string: single '}' is not allowed")!r}, exc.args
else:
    raise AssertionError('stray brace accepted')
print('brace verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'brace verified\n', '')
