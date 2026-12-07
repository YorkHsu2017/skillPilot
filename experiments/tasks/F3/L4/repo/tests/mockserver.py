"""Tiny scripted HTTP server for tests. Do not modify."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MockServer:
    """Serve scripted responses on 127.0.0.1.

    add(method, path, *responses): path includes the query string and must match exactly.
    Each response is (status, body) or (status, body, headers). dict/list bodies are sent
    as JSON, str bodies as UTF-8 text/plain, bytes as-is, None as an empty body. Responses
    are consumed in order and the last one repeats. Unscripted routes return 404.
    """

    def __init__(self):
        self.routes = {}
        self.requests = []
        self._lock = threading.Lock()
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                with server._lock:
                    server.requests.append(
                        {"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body}
                    )
                    queue = server.routes.get((self.command, self.path))
                    if queue:
                        response = queue.pop(0) if len(queue) > 1 else queue[0]
                    else:
                        response = (404, {"error": "no route"})
                status, payload = response[0], response[1]
                headers = dict(response[2]) if len(response) > 2 else {}
                if isinstance(payload, (dict, list)):
                    data = json.dumps(payload).encode()
                    headers.setdefault("Content-Type", "application/json")
                elif isinstance(payload, str):
                    data = payload.encode()
                    headers.setdefault("Content-Type", "text/plain; charset=utf-8")
                elif isinstance(payload, bytes):
                    data = payload
                    headers.setdefault("Content-Type", "text/plain; charset=utf-8")
                else:
                    data = b""
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD" and status != 304:
                    self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _serve

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self.base_url = f"http://127.0.0.1:{self._httpd.server_address[1]}"

    def add(self, method, path, *responses):
        self.routes[(method, path)] = list(responses)

    def url(self, path=""):
        return self.base_url + path

    def paths(self, method=None):
        return [r["path"] for r in self.requests if method is None or r["method"] == method]

    def __enter__(self):
        threading.Thread(target=self._httpd.serve_forever, args=(0.02,), daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._httpd.shutdown()
        self._httpd.server_close()
