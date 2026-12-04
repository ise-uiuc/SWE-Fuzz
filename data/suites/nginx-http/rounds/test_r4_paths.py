import os

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('op', ['-f', '!-f', '-d', '!-d', '-e', '!-e', '-x', '!-x'])
@pytest.mark.parametrize('kind', ['loop', 'notdir', 'long', 'fifo'])
def test_rewrite_file_predicates_on_special_paths(tmp_path, op, kind):
    (tmp_path / 'file').write_bytes(b'plain')
    (tmp_path / 'loop').symlink_to('loop')
    os.mkfifo(tmp_path / 'fifo')
    target = {'loop': 'loop', 'notdir': 'file/child', 'long': 'a' * 256, 'fifo': 'fifo'}[kind]
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; disable_symlinks on;
      location / {{ if ({op} $request_filename) {{ return 200 yes; }}
        return 200 no; }} }}''') as n:
        assert n.request('/' + target)[::2] == (200, b'yes' if op.startswith('!') else b'no')
    if kind == 'loop':
        assert '(40: Too many levels of symbolic links)' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('dynamic', [False, True])
def test_realpath_root_failure_in_complex_response(tmp_path, dynamic):
    root = '@ROOT@/$arg_dir' if dynamic else '@ROOT@/absent'
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      root {root}; return 200 $realpath_root; }}''') as n:
        code, _, body = n.request('/?dir=absent')
        assert (code, body) == (200, b'')
    assert f'realpath() "{tmp_path}/absent" failed (2: No such file or directory)' in (tmp_path / 'error.log').read_text()


def test_dynamic_relative_root_and_regex_alias_path_variables(tmp_path):
    (tmp_path / 'files').mkdir()
    (tmp_path / 'files' / 'leaf').write_text('leaf')
    (tmp_path / 'linked').symlink_to('files', target_is_directory=True)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /root { root $arg_dir;
        return 200 "$document_root|$realpath_root|$request_filename"; }
      location ~ ^/alias/(.+)$ { alias linked/$1;
        return 200 "$document_root|$realpath_root|$request_filename"; }
    }''') as n:
        assert n.request('/root?dir=linked')[::2] == (200, f'{tmp_path}/linked|{tmp_path}/files|{tmp_path}/linked/root'.encode())
        assert n.request('/alias/leaf')[::2] == (200, f'{tmp_path}/linked/leaf|{tmp_path}/files/leaf|{tmp_path}/linked/leaf'.encode())
