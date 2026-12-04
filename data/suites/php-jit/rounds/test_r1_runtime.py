import http.client
import json
import os
import select
import signal
import shutil
import socket
import subprocess

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["tracing","function","1215","1235","off"])
def test_public_jit_blacklist_for_functions_methods_and_closures(tmp_path,mode):
    p=php_script(tmp_path,r'''
        function blocked($n) {$s=0;for($i=0;$i<$n;$i++) $s+=$i;return $s;}
        class Blacklisted {public function f($n) {return blocked($n)+1;}}
        $o=new Blacklisted;
        $f=fn($n)=>$n+2;
        opcache_jit_blacklist(blocked(...));
        opcache_jit_blacklist($o->f(...));
        opcache_jit_blacklist($f);
        opcache_jit_blacklist(strlen(...));
        opcache_jit_blacklist(blocked(...));
        for($i=0;$i<100;$i++) {$r=[blocked(10),$o->f(10),$f(10)];}
        opcache_jit_blacklist($f);
        echo json_encode($r),"\n";
    ''',mode)
    assert p.returncode==0,p.stderr
    assert p.stdout=="[45,46,12]\n"
    assert p.stderr==""


def test_zero_jit_buffer_status(tmp_path):
    p=php_script(tmp_path,'''$s=opcache_get_status(false)["jit"];
        echo json_encode([$s["enabled"],$s["on"],$s["kind"],$s["opt_level"],
                          $s["buffer_size"],$s["buffer_free"]]),"\\n";''',
        options=["opcache.jit_buffer_size=0"])
    assert p.returncode==0,p.stderr
    assert p.stdout=="[false,false,5,4,0,0]\n"
    assert p.stderr==""


@pytest.mark.parametrize("mode", ["tracing","1235","function"])
def test_cache_reset_restarts_jit_and_preloaded_counters(tmp_path,mode):
    preload=tmp_path/"preload.php"
    preload.write_text('''<?php
        function pre_sum($n) {$s=0;for($i=0;$i<$n;$i++) $s+=$i;return $s;}
        class PreSum {public function run($n) {return pre_sum($n)+1;}}
    ''')
    router=tmp_path/"router.php"
    bootstrap = 'require __DIR__."/preload.php";' if mode == "function" else ""
    router.write_text('<?php\n' + bootstrap + '''
        header("Content-Type: application/json");
        if($_SERVER["REQUEST_URI"]==="/reset") {
            echo json_encode([opcache_reset()]);return;
        }
        function hot_sum($n) {$s=0;for($i=0;$i<$n;$i++) $s+=$i;return $s;}
        $o=new PreSum;
        for($i=0;$i<80;$i++) {$a=hot_sum(10);$b=$o->run(10);}
        $s=opcache_get_status(false);
        echo json_encode([$a,$b,$s["opcache_statistics"]["manual_restarts"],$s["jit"]["on"]]);
    ''')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1",0))
        port=reservation.getsockname()[1]
    settings=["opcache.enable_cli=1","opcache.file_update_protection=0",
        "opcache.jit_buffer_size=16M",f"opcache.jit={mode}",
        "opcache.jit_hot_func=2","opcache.jit_hot_loop=2","opcache.jit_hot_return=2",
        "opcache.jit_hot_side_exit=2"]
    if mode != "function":
        settings.append(f"opcache.preload={preload}")
    if os.geteuid()==0 and mode != "function":
        settings.append("opcache.preload_user=root")
    cmd=[shutil.which("php"),"-n"]
    for setting in settings:
        cmd.extend(["-d",setting])
    cmd.extend(["-S",f"127.0.0.1:{port}",str(router)])
    proc=subprocess.Popen(cmd,cwd=tmp_path,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        ready,_,_=select.select([proc.stderr],[],[],10)
        assert ready,"PHP server did not report startup"
        startup=proc.stderr.readline().decode()
        assert f"Development Server (http://127.0.0.1:{port}) started" in startup,startup

        def request(path):
            conn=http.client.HTTPConnection("127.0.0.1",port,timeout=10)
            try:
                conn.request("GET",path)
                response=conn.getresponse()
                assert response.status==200
                return json.loads(response.read())
            finally:
                conn.close()

        assert request("/warm")==[45,46,0,True]
        assert request("/warm")==[45,46,0,True]
        assert request("/reset")==[True]
        assert request("/warm")==[45,46,1,True]
        assert request("/warm")==[45,46,1,True]
    finally:
        proc.send_signal(signal.SIGINT)
        proc.communicate(timeout=10)
