import http.client
import json
import select
import shutil
import signal
import socket
import subprocess

import pytest


@pytest.mark.parametrize("mode,root_limit", [("tracing", "1024"),
    ("tracing", "8"), ("1225", "1024"), ("1235", "1024"),
    ("function", "1024")])
def test_cached_callee_recompilation_across_cli_server_requests(tmp_path, mode, root_limit):
    library = tmp_path / "library.php"

    def write_library(version):
        library.write_text(f'''<?php
function callee(int $n): int {{return $n+{version};}}
class Target {{public function value(int $n): int {{return $n+{version+1};}}}}
const VERSION={version};
''')

    write_library(1)
    router = tmp_path / "router.php"
    router.write_text('''<?php
header("Content-Type: application/json");
if($_SERVER["REQUEST_URI"]==="/invalidate") {
    echo json_encode(opcache_invalidate(__DIR__."/library.php",true));return;
}
require __DIR__."/library.php";
function hot($n) {return callee($n)+1;}
function method_hot($o,$n) {return $o->value($n)+1;}
$o=new Target;
for($i=0;$i<100;$i++) {$a=hot(10);$b=method_hot($o,10);}
echo json_encode([$a,$b,VERSION,opcache_get_status(false)["jit"]["on"]]);
''')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    settings = ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                "opcache.validate_timestamps=0", "opcache.jit_buffer_size=32M",
                "opcache.jit=" + mode, "opcache.jit_hot_func=2",
                "opcache.jit_hot_loop=2", "opcache.jit_hot_return=2",
                "opcache.jit_hot_side_exit=2", "opcache.jit_prof_threshold=0",
                "opcache.jit_max_root_traces=" + root_limit,
                "display_errors=stderr", "log_errors=0"]
    cmd = [shutil.which("php"), "-n"]
    for setting in settings:
        cmd += ["-d", setting]
    cmd += ["-S", f"127.0.0.1:{port}", str(router)]
    proc = subprocess.Popen(cmd, cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        ready, _, _ = select.select([proc.stderr], [], [], 10)
        assert ready, "PHP server did not report startup"
        startup = proc.stderr.readline().decode()
        assert f"Development Server (http://127.0.0.1:{port}) started" in startup

        def request(path):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                conn.request("GET", path)
                response = conn.getresponse()
                assert response.status == 200
                return json.loads(response.read())
            finally:
                conn.close()

        assert request("/warm") == [12, 13, 1, True]
        assert request("/warm") == [12, 13, 1, True]
        write_library(3)
        assert request("/invalidate") is True
        assert request("/changed") == [14, 15, 3, True]
        assert request("/changed") == [14, 15, 3, True]
        write_library(1)
        assert request("/invalidate") is True
        assert request("/restored") == [12, 13, 1, True]
    finally:
        proc.send_signal(signal.SIGINT)
        proc.communicate(timeout=10)
