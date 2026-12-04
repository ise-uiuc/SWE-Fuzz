#!/usr/bin/env python3
"""The in-session proxy between an agent CLI and its model provider (AWS SigV4 or a bearer key). Codex speaks the
OpenAI Responses API to a model_provider with a base_url and an optional bearer key, and Bedrock's OpenAI-compatible endpoint
(POST https://bedrock-runtime.<region>.amazonaws.com/openai/v1/responses, model us.openai.<id>) wants AWS SigV4. So
codex.py run starts this proxy next to codex in the session container, on 127.0.0.1 only, and points codex's
provider at http://127.0.0.1:<port>/openai/v1 (no key). Each request is signed (service "bedrock", the region and
credentials of the AWS_* variables a Claude Code session on Bedrock gets) and sent on; the answer comes back as it
arrives (SSE unbuffered: each read is passed on as one HTTP chunk), an upstream error with its own status and body.
The proxy is a thread of the driver and stops with it. Stdlib only (hmac, hashlib): the container has no boto.

    proxy.py serve [--port P] [--port-file F] [--upstream URL]
        the proxy alone (a manual check): credentials and region from the environment; prints the port

A path outside /openai/ is refused (404) without a request upstream. The proxy logs one line per request (method,
path, status, bytes, ms) and never a header or a body.

Two hooks for the chat-completions drivers (agents/chat.py), both off by default: rewrite(path, body) -> body, called before the request is signed (Kimi's notices go into the
next tool message there), and tap(path, status, data), called once the answer has been passed on, with all of it
(the driver takes each request's usage from its SSE); an answer is held in memory only when tap is set. A rewrite
that raises ConnectionResetError drops the request: nothing goes upstream, the connection is closed, no tap (the
driver's guard once a round's calls are used up).

A bearer gateway instead of Bedrock (the Grok rounds: Grok Build through an OpenAI-compatible gateway): creds a
Bearer(key) and the upstream its base URL. The CLI's path /openai/v1/... goes upstream as /v1/... with
Authorization: Bearer <key>, no SigV4; everything else (the /openai/ guard, rewrite, tap, the stream) as for Bedrock.

A third hook, answer_filter(path) -> an object with feed(bytes) -> bytes and close() -> bytes, rewrites the answer as
it streams (the Grok driver's call gate, F-41: tool calls past the round's Nth are taken out of the model's answer
before the CLI sees them). With a filter the answer always goes on chunked.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import http.client
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, urlsplit

SERVICE = "bedrock"
PREFIX = "/openai/"
# the session's AWS_* (sandbox.bedrock_vars); AWS_REGION is no secret and never redacted
SECRETS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer",
       "transfer-encoding", "upgrade"}
# not passed upstream: ours to set (host, length, the signature) or a key codex should not have sent
DROP_UP = HOP | {"host", "content-length", "authorization", "accept-encoding", "expect"}
READ_TIMEOUT = 900.0                    # s without a byte from upstream (codex's own stream idle timeout is shorter)


def upstream_for(region: str) -> str:
    return f"https://bedrock-runtime.{region}.amazonaws.com"


class Bearer:
    """A gateway's bearer key (the module docstring); the upstream must be given."""
    region = ""

    def __init__(self, key: str):
        if not key or not key.strip():
            raise SystemExit("proxy.py: an empty gateway key")
        self.key = key.strip()


class Creds:
    def __init__(self, access_key: str, secret_key: str, token: str = "", region: str = "us-east-1"):
        self.access_key, self.secret_key, self.token, self.region = access_key, secret_key, token, region

    @classmethod
    def from_env(cls, env=os.environ) -> "Creds":
        if not env.get("AWS_ACCESS_KEY_ID") or not env.get("AWS_SECRET_ACCESS_KEY"):
            raise SystemExit("proxy.py: AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY are not set")
        return cls(env["AWS_ACCESS_KEY_ID"], env["AWS_SECRET_ACCESS_KEY"], env.get("AWS_SESSION_TOKEN", ""),
                   env.get("AWS_REGION") or "us-east-1")


# ---------- SigV4 (docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv-create-signed-request.html) ----------
def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def canonical_request(method: str, path: str, query: str, headers: dict[str, str], body: bytes) -> tuple[str, str]:
    """(canonical request, signed header list). path as sent (already encoded once): encoded again, as SigV4 wants
    for every service but S3; headers: name -> value, the ones to sign."""
    q = sorted((quote(k, safe="-_.~"), quote(v, safe="-_.~")) for k, v in parse_qsl(query, keep_blank_values=True))
    hs = sorted((k.strip().lower(), " ".join(str(v).split())) for k, v in headers.items())
    signed = ";".join(k for k, _ in hs)
    return "\n".join([method.upper(), quote(path or "/", safe="/~"), "&".join(f"{k}={v}" for k, v in q),
                      "".join(f"{k}:{v}\n" for k, v in hs), signed, hashlib.sha256(body).hexdigest()]), signed


def signature(creds: Creds, service: str, amz_date: str, creq: str) -> tuple[str, str]:
    """(signature, credential scope) of a canonical request at amz_date (YYYYMMDDTHHMMSSZ)."""
    day = amz_date[:8]
    scope = f"{day}/{creds.region}/{service}/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(creq.encode()).hexdigest()])
    key = _hmac(_hmac(_hmac(_hmac(("AWS4" + creds.secret_key).encode(), day), creds.region), service), "aws4_request")
    return hmac.new(key, sts.encode(), hashlib.sha256).hexdigest(), scope


def sign(creds: Creds, method: str, host: str, path: str, query: str, body: bytes, content_type: str = "",
         service: str = SERVICE, amz_date: str | None = None) -> dict[str, str]:
    """The headers that make the request signed: Host, X-Amz-Date, X-Amz-Security-Token (temporary credentials),
    Authorization; Content-Type is signed too when given."""
    amz_date = amz_date or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    h = {"host": host, "x-amz-date": amz_date}
    if content_type:
        h["content-type"] = content_type
    if creds.token:
        h["x-amz-security-token"] = creds.token
    creq, signed = canonical_request(method, path, query, h, body)
    sig, scope = signature(creds, service, amz_date, creq)
    out = {"Host": host, "X-Amz-Date": amz_date,
           "Authorization": f"AWS4-HMAC-SHA256 Credential={creds.access_key}/{scope}, SignedHeaders={signed}, "
                            f"Signature={sig}"}
    if creds.token:
        out["X-Amz-Security-Token"] = creds.token
    return out


# ---------- the proxy ----------
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: "Proxy"

    def log_message(self, *a):          # our own line per request (proxy_log)
        pass

    def _body(self) -> bytes:
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            parts = []
            while True:
                n = int(self.rfile.readline().split(b";", 1)[0].strip() or b"0", 16)
                if n == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):     # trailers
                        pass
                    return b"".join(parts)
                parts.append(self.rfile.read(n))
                self.rfile.readline()
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _local(self, status: int, message: str) -> bytes:
        data = json.dumps({"error": {"message": f"proxy: {message}", "type": "proxy_error"}}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return data

    def _proxy(self) -> None:
        t0, sent, status = time.monotonic(), 0, 0
        path, _, query = self.path.partition("?")
        tap, kept = self.server.tap, []
        try:
            body = self._body()
            if not path.startswith(PREFIX):
                status = 404
                self._local(404, f"{path}: only {PREFIX}* is passed to Bedrock")
                return
            if self.server.rewrite is not None:
                body = self.server.rewrite(path, body)
            up = self.server.up
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() not in DROP_UP and not k.lower().startswith("x-amz-")}
            if isinstance(self.server.creds, Bearer):              # /openai/v1/x -> <upstream>/v1/x
                full = up.path.rstrip("/") + path[len(PREFIX) - 1:]
                headers["Authorization"] = f"Bearer {self.server.creds.key}"
            else:
                full = up.path.rstrip("/") + path
                headers.update(sign(self.server.creds, self.command, up.netloc, full, query, body,
                                    self.headers.get("Content-Type") or ""))
            headers["Content-Length"] = str(len(body))
            headers["Accept-Encoding"] = "identity"         # bytes as they come, never a compressed stream
            conn_cls = http.client.HTTPSConnection if up.scheme == "https" else http.client.HTTPConnection
            conn = conn_cls(up.hostname, up.port, timeout=self.server.read_timeout)
            try:
                try:
                    conn.request(self.command, full + (f"?{query}" if query else ""), body=body, headers=headers)
                    resp = conn.getresponse()
                except (OSError, http.client.HTTPException) as e:
                    status = 502
                    kept.append(self._local(502, f"upstream {up.netloc}: {type(e).__name__}: {e}"))
                    return
                status = resp.status
                self.send_response(resp.status, resp.reason)
                length = resp.getheader("Content-Length")
                filt = self.server.answer_filter(path) if self.server.answer_filter and status == 200 else None
                chunked = resp.chunked or length is None or filt is not None
                for k, v in resp.getheaders():
                    if k.lower() not in HOP and k.lower() != "content-length":
                        self.send_header(k, v)
                if chunked:
                    self.send_header("Transfer-Encoding", "chunked")
                else:
                    self.send_header("Content-Length", length)
                self.end_headers()
                while True:
                    data = resp.read1(65536)
                    last = not data
                    if filt is not None:
                        data = filt.close() if last else filt.feed(data)
                    if data:
                        sent += len(data)
                        if tap is not None:
                            kept.append(data)
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data) if chunked else data)
                        self.wfile.flush()
                    if last:
                        break
                if chunked:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
            finally:
                conn.close()
        except (BrokenPipeError, ConnectionResetError):            # codex went away (stopped at the cap)
            self.close_connection = True
        except OSError as e:                                       # upstream broke off mid-stream: end it here
            self.close_connection = True
            self.server.log(f"proxy: {self.command} {path}: {type(e).__name__}: {e}")
        finally:
            self.server.log(f"proxy: {self.command} {path} {status} {sent}B "
                            f"{round((time.monotonic() - t0) * 1000)}ms")
            if tap is not None and status:
                try:
                    tap(path, status, b"".join(kept))
                except Exception as e:                             # the record's loss, never the session's
                    self.server.log(f"proxy: tap: {type(e).__name__}: {e}")

    do_POST = do_GET = do_PUT = do_DELETE = _proxy


class Proxy(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, creds: Creds | Bearer, upstream: str | None = None, port: int = 0, log=None,
                 read_timeout: float = READ_TIMEOUT, rewrite=None, tap=None, answer_filter=None):
        self.creds, self.read_timeout, self.rewrite, self.tap = creds, read_timeout, rewrite, tap
        self.answer_filter = answer_filter
        if isinstance(creds, Bearer) and not upstream:
            raise SystemExit("proxy.py: a gateway key needs the gateway's upstream URL")
        self.up = urlsplit(upstream or upstream_for(creds.region))
        self._log = log or (lambda s: print(s, file=sys.stderr, flush=True))
        super().__init__(("127.0.0.1", port), Handler)

    def log(self, s: str) -> None:
        self._log(s)

    @property
    def port(self) -> int:
        return self.server_address[1]


def start(creds: Creds | Bearer, upstream: str | None = None, port: int = 0, log=None, rewrite=None, tap=None,
          answer_filter=None) -> Proxy:
    """The proxy on 127.0.0.1:port (0: a free one), serving in a daemon thread; .shutdown() stops it."""
    p = Proxy(creds, upstream, port, log, rewrite=rewrite, tap=tap, answer_filter=answer_filter)
    threading.Thread(target=p.serve_forever, daemon=True).start()
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--port-file", default=None)
    s.add_argument("--upstream", default=None, help="default https://bedrock-runtime.$AWS_REGION.amazonaws.com")
    a = ap.parse_args(argv)
    p = Proxy(Creds.from_env(), a.upstream, a.port)
    if a.port_file:
        with open(a.port_file + ".tmp", "w") as f:
            f.write(f"{p.port}\n")
        os.replace(a.port_file + ".tmp", a.port_file)
    print(f"proxy: 127.0.0.1:{p.port} -> {p.up.geturl()}", file=sys.stderr, flush=True)
    try:
        p.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
