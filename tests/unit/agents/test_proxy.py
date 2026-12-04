"""agents/proxy.py: the SigV4 signer against the AWS test suite's get-vanilla vector, the proxy against a local fake
upstream that checks each signature as Bedrock would; the bearer
mode; and the Grok call gate (CallGate, F-41) on an SSE answer. No network, no key: the AWS documentation's example
pair."""
import http.client
import json
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.helpers import ROOT  # noqa: F401  (sys.path)
from swefuzz.agents import proxy  # noqa: E402
from swefuzz.agents.chat import CallGate  # noqa: E402

AK, SK = "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"     # the SigV4 test suite's (no account)
TOKEN = "test-token-0000-not-a-token"
EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


class Vector(unittest.TestCase):
    """aws-sig-v4-test-suite/get-vanilla: GET / on example.amazonaws.com, service "service", 20150830T123600Z."""

    def test_get_vanilla(self):
        creds = proxy.Creds(AK, SK, region="us-east-1")
        creq, signed = proxy.canonical_request(
            "GET", "/", "", {"host": "example.amazonaws.com", "x-amz-date": "20150830T123600Z"}, b"")
        self.assertEqual(creq, "GET\n/\n\nhost:example.amazonaws.com\nx-amz-date:20150830T123600Z\n\n"
                               f"host;x-amz-date\n{EMPTY}")
        self.assertEqual(signed, "host;x-amz-date")
        self.assertEqual(proxy.hashlib.sha256(creq.encode()).hexdigest(),
                         "bb579772317eb040ac9ed261061d46c1f17a8133879d6129b6e1c25292927e63")
        h = proxy.sign(creds, "GET", "example.amazonaws.com", "/", "", b"", service="service",
                               amz_date="20150830T123600Z")
        self.assertEqual(h["Authorization"],
                         "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20150830/us-east-1/service/aws4_request, "
                         "SignedHeaders=host;x-amz-date, "
                         "Signature=5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31")
        self.assertEqual((h["Host"], h["X-Amz-Date"]), ("example.amazonaws.com", "20150830T123600Z"))
        self.assertNotIn("X-Amz-Security-Token", h)

    def test_session_token_is_signed(self):
        h = proxy.sign(proxy.Creds(AK, SK, TOKEN), "POST", "h", "/openai/v1/responses", "", b"{}",
                               "application/json", amz_date="20261016T000000Z")
        self.assertEqual(h["X-Amz-Security-Token"], TOKEN)
        self.assertIn("SignedHeaders=content-type;host;x-amz-date;x-amz-security-token,", h["Authorization"])
        self.assertIn("/20261016/us-east-1/bedrock/aws4_request,", h["Authorization"])

    def test_query_sorted_and_path_encoded_twice(self):
        creq, _ = proxy.canonical_request("GET", "/a%20b/c", "z=1&a=x y", {"host": "h"}, b"")
        self.assertEqual(creq.split("\n")[1:3], ["/a%2520b/c", "a=x%20y&z=1"])


class Upstream(BaseHTTPRequestHandler):
    """Bedrock as the proxy meets it: every request's signature checked with the example key (403 if wrong)."""
    protocol_version = "HTTP/1.1"
    server: "FakeBedrock"

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        auth = self.headers.get("Authorization") or ""
        fields = dict(p.strip().split("=", 1) for p in auth.removeprefix("AWS4-HMAC-SHA256 ").split(","))
        names = fields.get("SignedHeaders", "").split(";")
        creq, _ = proxy.canonical_request(self.command, self.path.partition("?")[0],
                                                  self.path.partition("?")[2],
                                                  {k: self.headers.get(k, "") for k in names}, body)
        want, scope = proxy.signature(proxy.Creds(AK, SK, region="us-east-1"), "bedrock",
                                              self.headers.get("X-Amz-Date", ""), creq)
        ok = fields.get("Signature") == want and fields.get("Credential") == f"{AK}/{scope}"
        self.server.seen.append({"path": self.path, "headers": dict(self.headers.items()), "body": body, "ok": ok})
        if not ok:
            return self.reply(403, b'{"message":"The request signature we calculated does not match"}')
        if self.path.endswith("/error"):
            return self.reply(429, b'{"message":"Too many tokens, please wait before trying again."}',
                              {"x-amzn-ErrorType": "ThrottlingException"})
        if json.loads(body or b"{}").get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for i in range(3):
                ev = f"event: response.output_text.delta\ndata: {json.dumps({'n': i})}\n\n".encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(ev), ev))
                self.wfile.flush()
                if i == 0:      # the rest only once the client holds the first event: no buffering in between
                    self.server.got_first.wait(10)
            self.wfile.write(b"0\r\n\r\n")
            return
        self.reply(200, json.dumps({"id": "resp_1", "echo": body.decode()}).encode(), {"x-amzn-RequestId": "r-1"})

    def reply(self, status, data, headers=None):
        self.send_response(status)
        for k, v in {"Content-Type": "application/json", **(headers or {})}.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FakeBedrock(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.seen, self.got_first = [], threading.Event()
        super().__init__(("127.0.0.1", 0), Upstream)


class Proxy(unittest.TestCase):
    def setUp(self):
        self.up = FakeBedrock()
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        self.addCleanup(self.up.server_close)
        self.addCleanup(self.up.shutdown)
        self.log = []
        self.proxy = self.start(f"http://127.0.0.1:{self.up.server_address[1]}")

    def start(self, upstream, creds=None):
        p = proxy.start(creds or proxy.Creds(AK, SK), upstream, log=self.log.append)
        self.addCleanup(p.server_close)
        self.addCleanup(p.shutdown)
        return p

    def logged(self):
        """The proxy's last line: written once the answer is sent, so a moment after the client has it."""
        for _ in range(100):
            if self.log:
                return self.log[-1]
            time.sleep(0.05)
        self.fail("no log line")

    def post(self, path, body, headers=None, proxy=None, chunked=False):
        c = http.client.HTTPConnection("127.0.0.1", (proxy or self.proxy).port, timeout=30)
        self.addCleanup(c.close)
        h = {"Content-Type": "application/json", **(headers or {})}
        if chunked:
            c.request("POST", path, body=iter([body[:5], body[5:]]), headers=h, encode_chunked=True)
        else:
            c.request("POST", path, body=body, headers=h)
        return c.getresponse()

    def test_signed_headers_and_body(self):
        body = json.dumps({"model": "us.openai.gpt-6-luna", "input": "hi ünï"}).encode()
        r = self.post("/openai/v1/responses", body, {"Authorization": "Bearer test-key-0000", "X-Amz-Date": "19700101T000000Z",
                                                     "X-Amz-Security-Token": "forged", "Accept-Encoding": "gzip",
                                                     "OpenAI-Beta": "responses=v1", "session_id": "s-1"})
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("x-amzn-RequestId"), "r-1")
        self.assertEqual(json.loads(r.read())["echo"], body.decode())
        seen = self.up.seen[-1]
        h = {k.lower(): v for k, v in seen["headers"].items()}
        self.assertTrue(seen["ok"])
        self.assertEqual(seen["body"], body)
        self.assertEqual(seen["path"], "/openai/v1/responses")
        self.assertTrue(h["authorization"].startswith(f"AWS4-HMAC-SHA256 Credential={AK}/"))
        self.assertNotIn("test-key-0000", json.dumps(seen["headers"]))     # codex's own Authorization is dropped
        self.assertNotIn("x-amz-security-token", h)                         # and its x-amz-*: none of ours here
        self.assertNotEqual(h["x-amz-date"], "19700101T000000Z")
        self.assertEqual(h["host"], f"127.0.0.1:{self.up.server_address[1]}")
        self.assertEqual((h["accept-encoding"], h["openai-beta"], h["session_id"]), ("identity", "responses=v1", "s-1"))
        self.assertRegex(self.logged(), r"^proxy: POST /openai/v1/responses 200 \d+B \d+ms$")
        self.assertNotIn(SK, "".join(self.log))

    def test_chunked_request_body_and_session_token(self):
        p = self.start(f"http://127.0.0.1:{self.up.server_address[1]}", proxy.Creds(AK, SK, TOKEN))
        r = self.post("/openai/v1/responses", b'{"input":"0123456789"}', proxy=p, chunked=True)
        self.assertEqual(r.status, 200)
        r.read()
        seen = self.up.seen[-1]
        self.assertTrue(seen["ok"])
        self.assertEqual(seen["body"], b'{"input":"0123456789"}')
        self.assertEqual(seen["headers"].get("X-Amz-Security-Token"), TOKEN)

    def test_upstream_path_prefix_is_signed(self):
        p = self.start(f"http://127.0.0.1:{self.up.server_address[1]}/base/")
        r = self.post("/openai/v1/responses", b"{}", proxy=p)
        self.assertEqual(r.status, 200)
        r.read()
        self.assertEqual((self.up.seen[-1]["path"], self.up.seen[-1]["ok"]), ("/base/openai/v1/responses", True))

    def test_sse_passed_on_as_it_comes(self):
        r = self.post("/openai/v1/responses", b'{"stream": true}')
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "text/event-stream"))
        t0 = time.monotonic()
        first = r.read1(65536)
        self.assertIn(b'data: {"n": 0}', first)
        self.assertFalse(self.up.got_first.is_set())        # the upstream is still holding events 1 and 2
        self.assertLess(time.monotonic() - t0, 5)
        self.up.got_first.set()
        rest = r.read()
        self.assertEqual((first + rest).count(b"event: response.output_text.delta"), 3)
        self.assertTrue((first + rest).endswith(b'data: {"n": 2}\n\n'))

    def test_upstream_error_passed_through(self):
        r = self.post("/openai/v1/error", b"{}")
        self.assertEqual(r.status, 429)
        self.assertEqual(r.getheader("x-amzn-ErrorType"), "ThrottlingException")
        self.assertEqual(json.loads(r.read()), {"message": "Too many tokens, please wait before trying again."})
        self.assertIn(" 429 ", self.logged())

    def test_wrong_key_is_refused_upstream(self):
        p = self.start(f"http://127.0.0.1:{self.up.server_address[1]}", proxy.Creds(AK, "not-the-key-0000"))
        r = self.post("/openai/v1/responses", b"{}", proxy=p)
        self.assertEqual(r.status, 403)
        self.assertIn(b"signature", r.read())

    def test_no_upstream_is_502(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()                                           # nothing listens there
        r = self.post("/openai/v1/responses", b"{}", proxy=self.start(f"http://127.0.0.1:{port}"))
        self.assertEqual(r.status, 502)
        self.assertEqual(json.loads(r.read())["error"]["type"], "proxy_error")

    def test_only_openai_paths(self):
        r = self.post("/model/us.anthropic.claude-opus-5-5/invoke", b"{}")
        self.assertEqual(r.status, 404)
        r.read()
        self.assertEqual(self.up.seen, [])

    def test_loopback_only(self):
        self.assertEqual(self.proxy.server_address[0], "127.0.0.1")
        self.assertEqual(proxy.upstream_for("us-east-1"), "https://bedrock-runtime.us-east-1.amazonaws.com")
        p = proxy.Proxy(proxy.Creds(AK, SK, region="us-west-2"))
        self.addCleanup(p.server_close)
        self.assertEqual(p.up.netloc, "bedrock-runtime.us-west-2.amazonaws.com")

    def test_credentials_from_the_environment(self):
        c = proxy.Creds.from_env({"AWS_ACCESS_KEY_ID": AK, "AWS_SECRET_ACCESS_KEY": SK})
        self.assertEqual((c.access_key, c.token, c.region), (AK, "", "us-east-1"))
        with self.assertRaises(SystemExit):
            proxy.Creds.from_env({"AWS_ACCESS_KEY_ID": AK})



class Bearer(unittest.TestCase):
    """The bearer mode (the Grok rounds' gateway, Kimi on Moonshot, Grok on xAI): /openai/v1/x -> <upstream>/v1/x
    with the key as a Bearer token, the CLI's own Authorization dropped, no SigV4."""

    def test_bearer_path_and_key(self):
        seen = []

        class Gw(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append((self.path, self.headers.get("Authorization"), self.headers.get("X-Amz-Date")))
                data = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        gw = ThreadingHTTPServer(("127.0.0.1", 0), Gw)
        threading.Thread(target=gw.serve_forever, daemon=True).start()
        self.addCleanup(gw.server_close)
        self.addCleanup(gw.shutdown)
        p = proxy.start(proxy.Bearer("gw-key-0000-not-a-key"), f"http://127.0.0.1:{gw.server_address[1]}",
                                log=lambda s: None)
        self.addCleanup(p.server_close)
        self.addCleanup(p.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", p.port, timeout=30)
        c.request("POST", "/openai/v1/chat/completions", body=b"{}", headers={"Authorization": "Bearer dummy"})
        r = c.getresponse()
        self.assertEqual((r.status, r.read()), (200, b'{"ok": true}'))
        c.close()
        self.assertEqual(seen, [("/v1/chat/completions", "Bearer gw-key-0000-not-a-key", None)])

    def test_bearer_needs_an_upstream_and_a_key(self):
        with self.assertRaises(SystemExit):
            proxy.Proxy(proxy.Bearer("k" * 20), None)
        with self.assertRaises(SystemExit):
            proxy.Bearer("  ")


def sse(*chunks) -> bytes:
    return b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n"


def call(i, cid, name="run_terminal_cmd", args='{"command":"ls"}'):
    return {"choices": [{"index": 0, "delta": {"tool_calls": [
        {"index": i, "id": cid, "type": "function", "function": {"name": name, "arguments": args}}]}}]}


class Gate(unittest.TestCase):
    """CallGate (F-41): the Grok driver's strict call gate in the proxy. Of the calls in one answer only the places
    left reach the CLI; split anywhere in the stream, the answer is read the same."""

    def feed_split(self, gate: CallGate, data: bytes, cut: int) -> bytes:
        return gate.feed(data[:cut]) + gate.feed(data[cut:]) + gate.close()

    def calls_of(self, data: bytes) -> list[str]:
        out = []
        for line in data.split(b"\n"):
            if line.startswith(b"data: {"):
                for ch in json.loads(line[6:])["choices"]:
                    out += [t["id"] for t in (ch.get("delta") or {}).get("tool_calls") or []]
        return out

    def test_calls_past_the_room_are_dropped_wherever_the_stream_is_cut(self):
        data = sse({"choices": [{"index": 0, "delta": {"content": "x"}}]}, call(0, "a"), call(1, "b"), call(2, "c"),
                   {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
        for cut in range(0, len(data), 7):
            out = self.feed_split(CallGate(2), data, cut)
            self.assertEqual(self.calls_of(out), ["a", "b"], cut)
            self.assertIn(b'"finish_reason": "tool_calls"', out)
            self.assertTrue(out.endswith(b"data: [DONE]\n\n"))

    def test_no_room_no_call_and_finish_reason_stop(self):
        data = sse(call(0, "a"), {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
        out = self.feed_split(CallGate(0), data, 10)
        self.assertEqual(self.calls_of(out), [])
        self.assertIn(b'"finish_reason": "stop"', out)

    def test_an_answer_within_the_room_passes_unchanged(self):
        data = sse(call(0, "a"), call(1, "b"), {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
        self.assertEqual(self.feed_split(CallGate(5), data, 13), data)

    def test_a_json_body(self):
        body = json.dumps({"choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
            "role": "assistant", "tool_calls": [{"id": f"c{i}", "function": {"name": "x"}} for i in range(4)]}}]})
        g = CallGate(1)
        out = json.loads(g.feed(body.encode()) + g.close())
        self.assertEqual([t["id"] for t in out["choices"][0]["message"]["tool_calls"]], ["c0"])

    def test_through_the_proxy(self):
        """The filter applied to an upstream SSE answer as the proxy streams it."""
        data = sse(call(0, "a"), call(1, "b"), call(2, "c"))

        class Up(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                for k in range(0, len(data), 9):
                    self.wfile.write(data[k:k + 9])
                    self.wfile.flush()
        up = ThreadingHTTPServer(("127.0.0.1", 0), Up)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        self.addCleanup(up.server_close)
        self.addCleanup(up.shutdown)
        p = proxy.start(proxy.Bearer("gw-key-0000-not-a-key"), f"http://127.0.0.1:{up.server_address[1]}",
                                log=lambda s: None, answer_filter=lambda path: CallGate(1))
        self.addCleanup(p.server_close)
        self.addCleanup(p.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", p.port, timeout=30)
        c.request("POST", "/openai/v1/chat/completions", body=b"{}")
        got = c.getresponse().read()
        c.close()
        self.assertEqual(self.calls_of(got), ["a"])


if __name__ == "__main__":
    unittest.main()
