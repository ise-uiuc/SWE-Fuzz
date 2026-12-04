import pytest


@pytest.mark.parametrize('data', [
    b"print('plain')", b"print('plain')\n", b"print('plain')\r", b"print('plain')\r\n",
    b"# comment\nprint('plain')", b"\nprint('plain')", b"#coding\n# coding: utf-8\nprint('plain')",
    b"# coding=\tUTF_8\nprint('plain')", b"# coding: utf-8-custom\nprint('plain')",
    b"\xef\xbb\xbfprint('plain')", b"\xef\xbb\xbf# coding: utf-8\nprint('plain')",
    b"# coding: latin-1\nprint('pl\xe1in'.replace('\xe1','a'))",
    b"#!/usr/bin/python\r\n# coding: iso_8859_1\r\nprint('pl\xe1in'.replace('\xe1','a'))\r\n",
    b"# coding: iso-latin-1-custom\nprint('pl\xe1in'.replace('\xe1','a'))",
    b"# coding: cp1252\nprint('pl\xe1in'.replace('\xe1','a'))",
    b"# coding: shift_jis\nprint('plain')",
    b"#coding: utf-8\n" + b'#'*10000 + b"\nprint('plain')",
    b"print('plain'); # coding: not-a-codec\n",
])
def test_source_files(run_cli, tmp_path, data):
    path = tmp_path / 'source.py'
    path.write_bytes(data)
    result = run_cli(str(path))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'plain\n'
    assert result.stderr == ''


@pytest.mark.parametrize('data,message', [
    (b'# coding: bad_codec\npass\n', 'unknown encoding: bad_codec'),
    (b'\xef\xbb\xbf# coding: latin-1\npass\n', 'encoding problem: iso-8859-1 with BOM'),
    (b'\xef\xbb\xbf# first\n# coding: latin-1\npass\n', 'encoding problem: iso-8859-1 with BOM'),
    (b"print('\xff')\n", 'Non-UTF-8 code starting with'),
    (b'pass\x00\n', 'source code cannot contain null bytes'),
    (b'# coding: ascii\n"\xff"\n', "'ascii' codec can't decode byte 0xff"),
])
def test_source_decoding_errors(run_cli, tmp_path, data, message):
    path = tmp_path / 'bad_encoding.py'
    path.write_bytes(data)
    result = run_cli(str(path))
    assert result.exit_code == 1
    assert result.stdout == ''
    assert 'SyntaxError:' in result.stderr
    assert message in result.stderr


@pytest.mark.parametrize('args', [(), ('-',), ('-x', '-')])
def test_stdin_and_skip_first_line(run_cli, args):
    source = 'if True:\n    print(3 + 4)\n'
    result = run_cli(*args, stdin=source)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '7\n'
    assert result.stderr == ''


def test_skip_script_header(run_cli, tmp_path):
    path = tmp_path / 'header.py'
    path.write_bytes(b'garbage header\n# coding: latin-1\nprint("caf\xe9")\n')
    result = run_cli('-x', str(path))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'café\n'
    assert result.stderr == ''


@pytest.mark.parametrize('flag,debug,doc', [('', True, 'module doc'), ('-O', False, 'module doc'), ('-OO', False, None)])
def test_optimization_modes(run_cli, flag, debug, doc):
    code = '''"module doc"
def f():
    "function doc"
    assert False, 'assertion'
    return 4
print(__debug__, repr(__doc__), repr(f.__doc__))
try: print(f())
except AssertionError as e: print(str(e))
'''
    result = run_cli(*([flag] if flag else []), '-c', code)
    assert result.exit_code == 0, result.stderr
    function_doc = 'function doc' if doc else None
    assert result.stdout == f'{debug} {doc!r} {function_doc!r}\n' + ('assertion\n' if debug else '4\n')
    assert result.stderr == ''


@pytest.mark.parametrize('source,message', [
    ('assert (True, False)', 'assertion is always true, perhaps remove parentheses?'),
    ('x = "a" is "b"', '"is" with \'str\' literal. Did you mean "=="?'),
    ('x = 1 is not 2', '"is not" with \'int\' literal. Did you mean "!="?'),
    ('x = "\\q"', '"\\q" is an invalid escape sequence. Did you mean "\\\\q"? A raw string is also an option.'),
    ('x = 1and 2', 'invalid decimal literal'),
])
def test_syntax_warnings_as_errors(run_cli, source, message):
    result = run_cli('-W', 'error::SyntaxWarning', '-c', source)
    assert result.exit_code == 1
    assert result.stdout == ''
    assert result.stderr.splitlines()[-1] == 'SyntaxError: ' + message


def test_compile_cli_tools(run_cli, tmp_path):
    path = tmp_path / 'sample.py'
    path.write_text('answer = 6 * 7\n')
    result = run_cli('-m', 'py_compile', str(path))
    assert (result.exit_code, result.stdout, result.stderr) == (0, '', '')
    pycs = list((tmp_path / '__pycache__').glob('sample.*.pyc'))
    assert len(pycs) == 1
    result = run_cli('-c', 'import marshal,sys; c=marshal.loads(open(sys.argv[1],"rb").read()[16:]); ns={}; exec(c,ns); print(ns["answer"],c.co_consts)', str(pycs[0]))
    assert (result.exit_code, result.stdout, result.stderr) == (0, '42 (6,)\n', '')
    result = run_cli('-m', 'compileall', '-q', '-f', '-o', '0', '-o', '1', '-o', '2', str(tmp_path))
    assert (result.exit_code, result.stdout, result.stderr) == (0, '', '')
    assert len(list((tmp_path / '__pycache__').glob('sample.*.pyc'))) == 3
    result = run_cli('-m', 'ast', str(path))
    assert result.exit_code == 0, result.stderr
    assert "Name(id='answer', ctx=Store())" in result.stdout
    assert 'op=Mult()' in result.stdout
    assert result.stderr == ''
    result = run_cli('-m', 'dis', str(path))
    assert result.exit_code == 0, result.stderr
    assert 'STORE_NAME' in result.stdout and '(answer)' in result.stdout and 'LOAD_SMALL_INT          42' in result.stdout
    assert result.stderr == ''
    result = run_cli('-m', 'tokenize', '-e', str(path))
    assert result.exit_code == 0, result.stderr
    assert "NAME           'answer'" in result.stdout
    assert "STAR           '*'" in result.stdout
    assert result.stderr == ''


def test_interactive_stdin(run_cli):
    result = run_cli('-q', '-i', stdin='x = 3\nx + 4\nif True:\n    print(x)\n\n')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '7\n3\n'
    assert result.stderr == '>>> >>> >>> ... ... >>> \n'
