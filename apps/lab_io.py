"""Local JSON transport for EV, Edge and charger containers."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen


def post(url, data):
    request = Request(
        url,
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=2) as response:
        return json.load(response)


def serve(port, routes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                self.reply(200, {"status": "ok"})
            else:
                self.reply(404, {})

        def do_POST(self):
            if self.path not in routes:
                self.reply(404, {})
                return
            try:
                self.connection.settimeout(3)
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 8192:
                    raise ValueError("invalid body length")
                body = json.loads(self.rfile.read(length))
                self.reply(200, routes[self.path](body))
            except (TypeError, ValueError, KeyError, TimeoutError):
                self.reply(422, {"error": "invalid request"})
            except OSError:
                self.reply(503, {"error": "dependency unavailable"})

        def reply(self, status, payload):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
