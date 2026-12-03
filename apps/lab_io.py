"""Local JSON transport for EV, Edge and charger containers."""

from functools import cache
import json
from pathlib import Path
from ssl import PROTOCOL_TLS_SERVER, SSLContext, create_default_context
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen


TLS_DIRECTORY = Path("/run/lab-tls")


@cache
def client_context():
    return create_default_context(cafile=str(TLS_DIRECTORY / "ca.pem"))


def post(url, data):
    request = Request(
        url,
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=2, context=client_context()) as response:
        return json.load(response)


def serve(port, routes):
    class Handler(BaseHTTPRequestHandler):
        timeout = 3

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

    context = SSLContext(PROTOCOL_TLS_SERVER)
    context.load_cert_chain(TLS_DIRECTORY / "server/cert.pem", TLS_DIRECTORY / "server/key.pem")
    with ThreadingHTTPServer(("", port), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        server.serve_forever()
