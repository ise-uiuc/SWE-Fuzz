"""Listen-option merging and server-name diagnostics through nginx's CLI."""

import signal
import time

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize(
    "options,warnings",
    [
        (("", "bind"), 0),
        (("", "proxy_protocol", "bind proxy_protocol"), 1),
    ],
)
def test_explicit_listen_options_after_protocol_merge(tmp_path, run_cli, options, warnings):
    servers = "\n".join(
        f"server {{ listen 127.0.0.1:@PORT@ {option}; server_name s{i}.test; }}"
        for i, option in enumerate(options)
    )
    nginx = Nginx(tmp_path, servers)
    result = run_cli(*nginx.args[1:], "-T")
    assert result.exit_code == 0, result.stderr
    assert "test is successful" in result.stderr
    assert result.stderr.count("protocol options redefined") == warnings
    assert nginx.conf.read_text() in result.stdout


@pytest.mark.parametrize("level", ["warn", "emerg"])
def test_duplicate_server_name_respects_log_level_on_reload(tmp_path, level):
    nginx = Nginx(tmp_path, '''
        server {
            listen 127.0.0.1:@PORT@;
            server_name shared.test;
            return 200 before;
        }
        server {
            listen 127.0.0.1:@PORT@;
            server_name other.test;
            return 200 second;
        }
    ''')
    nginx.conf.write_text(
        nginx.conf.read_text()
        .replace("master_process off;", "master_process on;")
        .replace("error.log info;", f"error.log {level};")
    )
    # Nginx starts the executable on PATH using subprocess.Popen.
    with nginx:
        assert nginx.request(headers={"Host": "shared.test"})[::2] == (200, b"before")
        nginx.conf.write_text(
            nginx.conf.read_text()
            .replace("server_name other.test;", "server_name shared.test;")
            .replace("return 200 before;", "return 200 after;")
        )
        nginx.proc.send_signal(signal.SIGHUP)
        deadline = time.monotonic() + 5
        observed = None
        while time.monotonic() < deadline:
            try:
                observed = nginx.request(headers={"Host": "shared.test"})[::2]
            except OSError:
                pass
            if observed == (200, b"after"):
                break
            time.sleep(0.02)
        assert observed == (200, b"after"), (observed, (tmp_path / "error.log").read_text())

    log = (tmp_path / "error.log").read_text()
    assert ('conflicting server name "shared.test"' in log) == (level == "warn"), log
